"""The local-training CLI binds the running code to the job's commit (#159): the checkout
must be clean in the code paths, its HEAD must be the job's `code_sha`, and the `app`
package that runs must be the one in that checkout. Synthetic rows only."""

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from tests.support import training_rows
from tests.support.training_rows import TINY

import app.learning.local_training as module
from app.core.contracts import sha256_ref
from app.learning.lifecycle import DatasetManifest, DatasetStore, Split
from app.learning.local_training import LocalTrainingRefused, main, running_commit
from app.storage.db import connect, migrate
from app.storage.registry import ArtifactRegistry

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(GIT is None, reason="git is not on PATH")


def _git(repo: Path, *args: str) -> str:
    assert GIT is not None
    done = subprocess.run([GIT, "-C", str(repo), *args], capture_output=True, text=True,
                          check=True)  # fmt: skip
    return done.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (repo / "uv.lock").write_text("", encoding="utf-8")
    (repo / "notes.md").write_text("", encoding="utf-8")
    (repo / "migrations").mkdir()
    (repo / "migrations" / "0001.sql").write_text("-- schema\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return repo


def test_a_clean_checkout_gives_its_head(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    assert running_commit(repo, files=[repo / "backend" / "app" / "__init__.py"]) == head


def test_a_change_outside_the_code_paths_does_not_matter(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "notes.md").write_text("edited", encoding="utf-8")
    (repo / "scratch.txt").write_text("new", encoding="utf-8")
    head = _git(repo, "rev-parse", "HEAD")
    assert running_commit(repo, files=[repo / "backend" / "app" / "__init__.py"]) == head


@pytest.mark.parametrize("path", ["backend/app/__init__.py", "backend/app/new.py",
                                  "pyproject.toml", "uv.lock", "migrations/0001.sql",
                                  "migrations/0002.sql"])  # fmt: skip
def test_a_change_in_the_code_paths_is_refused(tmp_path: Path, path: str) -> None:
    repo = _repo(tmp_path)
    (repo / path).write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(LocalTrainingRefused, match="not clean"):
        running_commit(repo, files=[repo / "backend" / "app" / "__init__.py"])


def test_a_package_from_outside_the_checkout_is_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    elsewhere = tmp_path / "elsewhere" / "app"
    elsewhere.mkdir(parents=True)
    (elsewhere / "mod.py").write_text("", encoding="utf-8")
    with pytest.raises(LocalTrainingRefused, match="not a tracked file"):
        running_commit(repo, files=[elsewhere / "mod.py"])


def test_a_folder_that_is_not_a_checkout_is_refused(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    (plain / "backend" / "app").mkdir(parents=True)
    with pytest.raises(LocalTrainingRefused, match="git"):
        running_commit(plain, files=[])


def test_a_subdirectory_is_not_the_checkout(tmp_path: Path) -> None:
    """`git -C backend status -- backend/app` sees nothing: only the top level is checked."""
    repo = _repo(tmp_path)
    (repo / "backend" / "app" / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(LocalTrainingRefused, match="top level"):
        running_commit(repo / "backend", files=[repo / "backend" / "app" / "__init__.py"])


def test_an_ignored_file_that_runs_is_refused(tmp_path: Path) -> None:
    """`*.py[cod]` also ignores `.pyd`, which Python imports before a `.py` of that name."""
    repo = _repo(tmp_path)
    (repo / ".gitignore").write_text("*.py[cod]\n", encoding="utf-8")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "ignore")
    shadow = repo / "backend" / "app" / "trainer.pyd"
    shadow.write_bytes(b"MZ")
    with pytest.raises(LocalTrainingRefused, match="not a tracked file"):
        running_commit(repo, files=[repo / "backend" / "app" / "__init__.py", shadow])


def test_the_default_checks_the_imported_app_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    seen: list[bool] = []

    def imported() -> list[Path]:
        seen.append(True)
        return [tmp_path / "elsewhere.py"]

    monkeypatch.setattr(module, "app_module_files", imported)
    with pytest.raises(LocalTrainingRefused, match="not a tracked file"):
        running_commit(repo)
    assert seen


def test_this_checkout_runs_its_own_tracked_app_modules() -> None:
    """The real default on the real checkout: skipped where the checkout is not clean."""
    import app

    repo = Path(app.__file__).resolve().parents[2]
    status = _git(repo, "status", "--porcelain", "--untracked-files=all", "--",
                  *module.BOUND_PATHS)  # fmt: skip
    if status:
        pytest.skip("the checkout is not clean in the code paths")
    assert running_commit(repo) == _git(repo, "rev-parse", "HEAD")
    assert len(module.app_module_files()) > 10


def _inputs(tmp_path: Path, commit: str, **change: Any) -> list[str]:
    data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in training_rows.rows())
    export = tmp_path / "dataset.jsonl"
    export.write_bytes(data.encode("utf-8"))
    db = tmp_path / "t.db"
    conn = connect(db)
    migrate(conn)
    t0 = datetime(2026, 2, 1, tzinfo=UTC)
    DatasetStore(conn).save(DatasetManifest(
        dataset_id="synthetic", version="1", source_refs=["synthetic"],
        window_start=t0, window_end=t0 + timedelta(days=30),
        splits=[Split(name="train", start=t0, end=t0 + timedelta(days=20)),
                Split(name="validation", start=t0 + timedelta(days=20),
                      end=t0 + timedelta(days=30))],
        content_hash=sha256_ref(export.read_bytes()),
    ))  # fmt: skip
    conn.close()
    job: dict[str, Any] = {
        "job_id": "j1", "protocol_hash": "sha256:" + "0" * 64,
        "config": {k: v for k, v in TINY.as_json.items() if k != "seeds"},
        "dataset_path": "dataset.jsonl", "dataset_hash": sha256_ref(export.read_bytes()),
        "code_sha": commit, "seeds": TINY.seeds, "model_id": "m04-lgbm", "model_version": "1",
    }  # fmt: skip
    job.update(change)
    spec = tmp_path / "job.json"
    spec.write_text(json.dumps(job), encoding="utf-8")
    return [str(spec), "--export", str(export), "--dataset-ref", "synthetic@1",
            "--db", str(db), "--artifacts", str(tmp_path / "models"),
            "--evidence", "dataset:synthetic@1"]  # fmt: skip


def test_the_cli_registers_a_candidate_from_the_running_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    commit = "c" * 40
    monkeypatch.setattr(module, "running_commit", lambda repo, **kw: commit)
    assert main(_inputs(tmp_path, commit)) == 0
    assert "m04-lgbm@1" in capsys.readouterr().out
    conn = connect(tmp_path / "t.db")
    assert ArtifactRegistry(conn).get("model", "m04-lgbm", "1") is not None
    conn.close()
    files = module.DiskModelArtifacts(tmp_path / "models").files("m04-lgbm", "1")
    assert files is not None and files.weights
    assert files.card.training is not None and files.card.training.code_commit == commit


def test_the_cli_refuses_a_job_of_another_commit_before_the_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(module, "running_commit", lambda repo, **kw: "d" * 40)
    args = _inputs(tmp_path, "c" * 40)
    fresh = tmp_path / "fresh.db"
    args[args.index("--db") + 1] = str(fresh)
    assert main(args) == 2
    assert "commit" in capsys.readouterr().err
    assert not fresh.exists()
    args[args.index("--db") + 1] = str(tmp_path / "t.db")
    assert main(args) == 2
    conn = connect(tmp_path / "t.db")
    assert ArtifactRegistry(conn).get("model", "m04-lgbm", "1") is None
    conn.close()


def test_the_cli_refuses_a_checkout_that_is_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def dirty(repo: Path, **kw: Any) -> str:
        raise LocalTrainingRefused("the checkout is not clean in backend/app")

    monkeypatch.setattr(module, "running_commit", dirty)
    assert main(_inputs(tmp_path, "c" * 40)) == 2
    assert "not clean" in capsys.readouterr().err


def test_the_cli_refuses_an_invalid_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(module, "running_commit", lambda repo, **kw: "c" * 40)
    args = _inputs(tmp_path, "c" * 40)
    Path(args[0]).write_text("{}", encoding="utf-8")
    assert main(args) == 2
    assert "not a valid job" in capsys.readouterr().err


def test_a_row_with_a_unicode_line_separator_is_read_whole() -> None:
    """`str.splitlines` also breaks on U+2028/U+0085, which the export's
    `ensure_ascii=False` leaves raw in text fields: rows split on newline bytes only."""
    note = "a" + chr(0x2028) + "b" + chr(0x85) + "c" + chr(0x2029) + "d"
    rows = [{"note": note}, {"note": "plain"}]
    assert len(note.splitlines()) == 4  # what str.splitlines would have done
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    assert module.read_rows(data) == rows


def test_a_row_that_is_not_json_is_refused() -> None:
    with pytest.raises(LocalTrainingRefused, match="row 2"):
        module.read_rows(b'{"a": 1}\n{not json\n')


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_a_module_hidden_from_git_status_is_compared_by_content(tmp_path: Path, flag: str) -> None:
    """`git status` does not report a file marked assume-unchanged or skip-worktree: each
    running module's bytes are hashed and compared with HEAD's blob."""
    repo = _repo(tmp_path)
    init = repo / "backend" / "app" / "__init__.py"
    _git(repo, "update-index", flag, "backend/app/__init__.py")
    init.write_text("changed = True\n", encoding="utf-8")
    assert _git(repo, "status", "--porcelain") == ""
    with pytest.raises(LocalTrainingRefused, match=r"__init__.py is not HEAD's"):
        running_commit(repo, files=[init])


@pytest.mark.parametrize(("extra", "expected"), [([], "."), (["--repo", "some/checkout"],
                                                              "some/checkout")])  # fmt: skip
def test_the_cli_checks_the_repo_it_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: list[str], expected: str
) -> None:
    seen: list[Path] = []

    def record(repo: Path, **kw: Any) -> str:
        seen.append(repo)
        raise LocalTrainingRefused("stop here")

    monkeypatch.setattr(module, "running_commit", record)
    assert main([*_inputs(tmp_path, "c" * 40), *extra]) == 2
    assert seen == [Path(expected)]


def test_a_hidden_edit_to_a_code_path_that_is_not_imported_is_refused(tmp_path: Path) -> None:
    """Every tracked file in the code paths is hashed, not only the imported modules."""
    repo = _repo(tmp_path)
    _git(repo, "update-index", "--assume-unchanged", "uv.lock")
    (repo / "uv.lock").write_text("changed", encoding="utf-8")
    assert _git(repo, "status", "--porcelain") == ""
    with pytest.raises(LocalTrainingRefused, match=r"uv\.lock is not HEAD's"):
        running_commit(repo, files=[repo / "backend" / "app" / "__init__.py"])


def test_no_running_modules_is_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    with pytest.raises(LocalTrainingRefused, match="no app module"):
        running_commit(repo, files=[])


def test_a_row_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(LocalTrainingRefused, match="row 2 is not a JSON object"):
        module.read_rows(b'{"a": 1}\n[1]\n')


def test_a_deeply_nested_row_is_refused() -> None:
    with pytest.raises(LocalTrainingRefused, match="row 1"):
        module.read_rows(b"[" * 100_000 + b"]" * 100_000 + b"\n")


def test_the_cli_reports_a_training_refusal_and_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    commit = "c" * 40
    monkeypatch.setattr(module, "running_commit", lambda repo, **kw: commit)
    args = [a for a in _inputs(tmp_path, commit) if a not in ("--evidence",
                                                               "dataset:synthetic@1")]  # fmt: skip
    assert main(args) == 2
    assert "REFUSED: a candidate needs evidence refs" in capsys.readouterr().err
    conn = connect(tmp_path / "t.db")
    assert ArtifactRegistry(conn).get("model", "m04-lgbm", "1") is None
    conn.close()
    assert not (tmp_path / "models").exists()

"""A model is trained locally from a pinned job and registered through the adapter path
(#159 slice 2). No VM bytes are registered: the export's bytes must be the job's dataset
and the registered dataset's, the code must be the job's commit, the card supports SHADOW
and DEMO (never LIVE), and the files on disk load only through the hash-checked adapter."""

import json
import shutil
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from tests.support import training_rows
from tests.support.training_rows import TINY

from app.core.contracts import sha256_ref
from app.core.enums import Mode
from app.learning.autonomy import ModelArtifacts
from app.learning.colab_import import job_config
from app.learning.colab_job import JobSpec
from app.learning.lifecycle import (
    OWNER_ACTOR,
    SYSTEM_ACTOR,
    DatasetManifest,
    DatasetStore,
    LifecycleRefused,
    ModelLifecycle,
    Split,
)
from app.learning.local_training import (
    DiskModelArtifacts,
    LocalTrainingRefused,
    train_and_register,
)
from app.learning.trainer import ADAPTER_MODULE, adapter_hash
from app.prediction.adapters.lightgbm_native import config_hash
from app.prediction.engine import Refused, load_for_evaluation
from app.storage.artifacts import ArtifactLoader
from app.storage.db import connect, migrate
from app.storage.registry import ArtifactRegistry

COMMIT = "c" * 40
D_REF = "synthetic@1"
T0 = datetime(2026, 2, 1, tzinfo=UTC)


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    c = connect(tmp_path / "t.db")
    migrate(c)
    yield c
    c.close()


def _export(tmp_path: Path, rows: list[dict[str, Any]] | None = None) -> Path:
    data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows or training_rows.rows())
    path = tmp_path / "dataset.jsonl"
    path.write_bytes(data.encode("utf-8"))
    return path


def _save_dataset(conn: sqlite3.Connection, export: Path, version: str = "1") -> None:
    day = timedelta(days=1)
    DatasetStore(conn).save(DatasetManifest(
        dataset_id="synthetic", version=version, source_refs=["synthetic"],
        window_start=T0, window_end=T0 + 30 * day,
        splits=[Split(name="train", start=T0, end=T0 + 20 * day),
                Split(name="validation", start=T0 + 20 * day, end=T0 + 30 * day)],
        content_hash=sha256_ref(export.read_bytes()),
    ))  # fmt: skip


def _job(export: Path, **change: Any) -> JobSpec:
    config = {k: v for k, v in TINY.as_json.items() if k != "seeds"}
    fields: dict[str, Any] = {
        "job_id": "j1", "protocol_hash": "sha256:" + "0" * 64, "config": config,
        "dataset_path": str(export), "dataset_hash": sha256_ref(export.read_bytes()),
        "code_sha": COMMIT, "seeds": TINY.seeds, "model_id": "m04-lgbm", "model_version": "1",
    }  # fmt: skip
    fields.update(change)
    return JobSpec(**fields)


def _run(conn: sqlite3.Connection, tmp_path: Path, job: JobSpec, export: Path,
         **kw: Any) -> Any:  # fmt: skip
    args: dict[str, Any] = {
        "dataset_ref": D_REF,
        "code_commit": COMMIT,
        "evidence_refs": [f"dataset:{D_REF}"],
    }
    args.update(kw)
    lifecycle = ModelLifecycle(conn, ArtifactRegistry(conn), DatasetStore(conn))
    return train_and_register(job, export, lifecycle=lifecycle,
                              artifacts=tmp_path / "models", **args)  # fmt: skip


def test_a_local_model_is_registered_as_a_candidate_and_loads_by_adapter(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    card = _run(conn, tmp_path, _job(export), export)
    assert card.supported_modes == [Mode.SHADOW, Mode.DEMO] and card.calibrated  # never LIVE
    assert card.artifact_hash == adapter_hash() and card.training.code_commit == COMMIT
    assert card.training.dataset_ref == D_REF and card.training.fold == 0
    registry = ArtifactRegistry(conn)
    assert registry.get("model", "m04-lgbm", "1") == card.manifest()
    life = ModelLifecycle(conn, registry, DatasetStore(conn))
    assert life.candidate("m04-lgbm", "1") is not None
    files = DiskModelArtifacts(tmp_path / "models").files("m04-lgbm", "1")
    assert files is not None and files.card == card and files.module == ADAPTER_MODULE
    assert sha256_ref(files.weights) == card.weights_hash
    loader = ArtifactLoader(registry, allowed_packages=("app.prediction.adapters",))
    model = load_for_evaluation(loader, registry, card=files.card, weights=files.weights,
                                module=files.module)  # fmt: skip
    assert model.predictor.card == card


def test_weights_changed_on_disk_do_not_load(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    _run(conn, tmp_path, _job(export), export)
    weights = tmp_path / "models" / "_registered" / "m04-lgbm" / "1" / "weights.json"
    w = json.loads(weights.read_bytes())
    w["temperature"] = "1.0"
    weights.write_text(json.dumps(w), encoding="utf-8")
    files = DiskModelArtifacts(tmp_path / "models").files("m04-lgbm", "1")
    assert files is not None
    registry = ArtifactRegistry(conn)
    loader = ArtifactLoader(registry, allowed_packages=("app.prediction.adapters",))
    with pytest.raises(Refused, match="weights"):
        load_for_evaluation(loader, registry, card=files.card, weights=files.weights,
                            module=files.module)  # fmt: skip


def test_the_export_must_be_the_jobs_and_the_registered_datasets(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="dataset_hash"):
        _run(conn, tmp_path, _job(export, dataset_hash="sha256:" + "1" * 64), export)
    with pytest.raises(LocalTrainingRefused, match="not registered"):
        _run(conn, tmp_path, _job(export), export, dataset_ref="synthetic@9")
    other = tmp_path / "other"
    other.mkdir()
    _save_dataset(conn, _export(other, training_rows.rows(seed=7)), version="2")
    with pytest.raises(LocalTrainingRefused, match="content hash"):
        _run(conn, tmp_path, _job(export), export, dataset_ref="synthetic@2")
    assert not (tmp_path / "models").exists()


def test_the_code_must_be_the_jobs_commit(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="commit"):
        _run(conn, tmp_path, _job(export), export, code_commit="d" * 40)


def test_an_existing_version_is_refused_and_left_untouched(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    _run(conn, tmp_path, _job(export), export)
    weights = tmp_path / "models" / "_registered" / "m04-lgbm" / "1" / "weights.json"
    before = weights.read_bytes()
    with pytest.raises(LocalTrainingRefused, match="already"):
        _run(conn, tmp_path, _job(export), export)
    assert weights.read_bytes() == before


def test_a_refused_training_leaves_no_files_and_no_registration(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """The trainer's leak check refuses a feature that is the label: nothing is kept."""
    leaky = [{**r, "features": {**r["features"], training_rows.FEATURES[1]: {
        "UP": "1", "DOWN": "-1", "FLAT": "0"}[r["barrier_labels"]["H1x1"]["outcome"]]}}
        for r in training_rows.rows()]  # fmt: skip
    export = _export(tmp_path, leaky)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match=r"leak|predicts"):
        _run(conn, tmp_path, _job(export), export)
    assert not (tmp_path / "models" / "_registered" / "m04-lgbm" / "1").exists()
    assert ArtifactRegistry(conn).get("model", "m04-lgbm", "1") is None


@pytest.mark.parametrize(("model_id", "version"), [
    ("../x", "1"), ("m", "../1"), ("a/b", "1"), ("m", ""), ("m.", "1"), ("m", "1.")])  # fmt: skip
def test_disk_artifacts_have_nothing_for_ids_that_are_not_plain_names(
    tmp_path: Path, model_id: str, version: str
) -> None:
    assert DiskModelArtifacts(tmp_path).files(model_id, version) is None


def test_disk_artifacts_are_none_when_absent(tmp_path: Path) -> None:
    assert DiskModelArtifacts(tmp_path).files("m04-lgbm", "1") is None


def test_a_card_changed_on_disk_does_not_load(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    card = _run(conn, tmp_path, _job(export), export)
    path = tmp_path / "models" / "_registered" / "m04-lgbm" / "1" / "card.json"
    path.write_text(card.model_copy(update={"supported_modes": [Mode.SHADOW, Mode.DEMO, Mode.LIVE]})
                    .model_dump_json(), encoding="utf-8")  # fmt: skip
    files = DiskModelArtifacts(tmp_path / "models").files("m04-lgbm", "1")
    assert files is not None
    registry = ArtifactRegistry(conn)
    loader = ArtifactLoader(registry, allowed_packages=("app.prediction.adapters",))
    with pytest.raises(Refused, match="not the registered one"):
        load_for_evaluation(loader, registry, card=files.card, weights=files.weights,
                            module=files.module)  # fmt: skip


def test_disk_artifacts_refuse_a_card_of_another_model_or_version(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """On a case-insensitive disk `M04-LGBM` is `m04-lgbm`'s folder: the card must name
    exactly the model and version asked for."""
    export = _export(tmp_path)
    _save_dataset(conn, export)
    _run(conn, tmp_path, _job(export), export)
    store = DiskModelArtifacts(tmp_path / "models")
    (tmp_path / "models" / "_registered" / "m04-lgbm" / "2").mkdir()
    for name in ("card.json", "weights.json"):
        (tmp_path / "models" / "_registered" / "m04-lgbm" / "2" / name).write_bytes(
            (tmp_path / "models" / "_registered" / "m04-lgbm" / "1" / name).read_bytes()
        )
    assert store.files("m04-lgbm", "2") is None  # refused, and the autonomy loop goes on


def test_disk_artifacts_are_the_autonomy_port(tmp_path: Path) -> None:
    port: ModelArtifacts = DiskModelArtifacts(tmp_path)  # mypy checks the protocol
    assert port.files("m04-lgbm", "1") is None


def test_the_card_records_the_jobs_config_and_seeds(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """Config provenance closes by construction: `Autonomy.refusals` reads config_hash."""
    export = _export(tmp_path)
    _save_dataset(conn, export)
    job = _job(export)
    card = _run(conn, tmp_path, job, export)
    assert card.training.config_hash == config_hash(job_config(job).as_json)
    assert card.training.seeds == job.seeds


def test_a_refused_candidate_removes_its_files(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: ModelLifecycle, card: Any, **kw: Any) -> None:
        raise LifecycleRefused("refused for the test")

    monkeypatch.setattr(ModelLifecycle, "propose_candidate", refuse)
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="refused for the test"):
        _run(conn, tmp_path, _job(export), export)
    assert not (tmp_path / "models" / "_registered" / "m04-lgbm" / "1").exists()


def test_no_evidence_is_refused_before_training(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="evidence"):
        _run(conn, tmp_path, _job(export), export, evidence_refs=[])


def test_an_export_that_is_not_the_jobs_bytes_is_refused_by_the_bytes_check(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """The dataset is registered with the job's hash: only the export's bytes differ."""
    export = _export(tmp_path)
    _save_dataset(conn, export)
    job = _job(export)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(LocalTrainingRefused, match="export's bytes"):
        _run(conn, tmp_path, job, _export(other, training_rows.rows(seed=7)))


def test_leftover_unregistered_files_block_the_version_and_stay(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    left = tmp_path / "models" / "_registered" / "m04-lgbm" / "1"
    left.mkdir(parents=True)
    (left / "card.json").write_text("left", encoding="utf-8")
    with pytest.raises(LocalTrainingRefused, match="already"):
        _run(conn, tmp_path, _job(export), export)
    assert (left / "card.json").read_text(encoding="utf-8") == "left"


def test_rows_that_are_not_objects_are_refused(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = tmp_path / "dataset.jsonl"
    export.write_bytes(b"[1, 2]\n")
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="training refused"):
        _run(conn, tmp_path, _job(export), export)


def test_disk_artifacts_are_none_with_only_one_file(tmp_path: Path) -> None:
    folder = tmp_path / "_registered" / "m04-lgbm" / "1"
    folder.mkdir(parents=True)
    (folder / "card.json").write_text("{}", encoding="utf-8")
    assert DiskModelArtifacts(tmp_path).files("m04-lgbm", "1") is None


def test_a_registered_version_with_no_folder_is_refused(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    _run(conn, tmp_path, _job(export), export)
    shutil.rmtree(tmp_path / "models" / "_registered" / "m04-lgbm" / "1")
    with pytest.raises(LocalTrainingRefused, match="already"):
        _run(conn, tmp_path, _job(export), export)


def test_another_failure_on_proposal_removes_the_files_and_propagates(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: ModelLifecycle, card: Any, **kw: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(ModelLifecycle, "propose_candidate", boom)
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(RuntimeError, match="boom"):
        _run(conn, tmp_path, _job(export), export)
    assert not (tmp_path / "models" / "_registered" / "m04-lgbm" / "1").exists()


def test_a_corrupt_card_is_none(tmp_path: Path) -> None:
    folder = tmp_path / "_registered" / "m04-lgbm" / "1"
    folder.mkdir(parents=True)
    (folder / "card.json").write_text("{", encoding="utf-8")
    (folder / "weights.json").write_text("{}", encoding="utf-8")
    assert DiskModelArtifacts(tmp_path).files("m04-lgbm", "1") is None


def test_registered_models_live_apart_from_colab_copies(tmp_path: Path) -> None:
    assert DiskModelArtifacts(tmp_path).directory("m", "1") == tmp_path / "_registered" / "m" / "1"


def test_a_version_that_is_not_a_plain_name_is_refused(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="not a plain"):
        _run(conn, tmp_path, _job(export, model_version="1."), export)


def test_a_dataset_ref_without_a_version_is_refused(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="not registered"):
        _run(conn, tmp_path, _job(export), export, dataset_ref="no-at")


def test_a_job_config_with_its_own_seeds_is_refused(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    job = _job(export, config={**TINY.as_json})
    with pytest.raises(LocalTrainingRefused, match="training refused"):
        _run(conn, tmp_path, job, export)


def test_an_unreadable_card_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "_registered" / "m04-lgbm" / "1"
    folder.mkdir(parents=True)
    for name in ("card.json", "weights.json"):
        (folder / name).write_text("{}", encoding="utf-8")

    def denied(self: Path) -> bytes:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", denied)
    assert DiskModelArtifacts(tmp_path).files("m04-lgbm", "1") is None


def test_a_lightgbm_error_in_training_is_a_refusal(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import lightgbm as lgb

    import app.learning.local_training as module

    def fail(*a: Any, **kw: Any) -> None:
        raise lgb.basic.LightGBMError("degenerate fold")

    monkeypatch.setattr(module, "train", fail)
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="degenerate fold"):
        _run(conn, tmp_path, _job(export), export)


def test_a_deeply_nested_card_is_none(tmp_path: Path) -> None:
    folder = tmp_path / "_registered" / "m04-lgbm" / "1"
    folder.mkdir(parents=True)
    (folder / "card.json").write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    (folder / "weights.json").write_text("{}", encoding="utf-8")
    assert DiskModelArtifacts(tmp_path).files("m04-lgbm", "1") is None


def test_a_card_of_another_model_id_is_none(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    _run(conn, tmp_path, _job(export), export)
    root = tmp_path / "models" / "_registered"
    shutil.copytree(root / "m04-lgbm", root / "OTHER")
    assert DiskModelArtifacts(tmp_path / "models").files("OTHER", "1") is None


def test_a_missing_export_is_a_refusal(conn: sqlite3.Connection, tmp_path: Path) -> None:
    export = _export(tmp_path)
    _save_dataset(conn, export)
    job = _job(export)
    with pytest.raises(LocalTrainingRefused, match="export"):
        _run(conn, tmp_path, job, tmp_path / "missing.jsonl")


def test_the_registered_folder_is_never_a_model_id(tmp_path: Path) -> None:
    """`ColabRunner` copies to `<root>/<model_id>/`; ids start alphanumeric, so no job's
    copy can land in `_registered`."""
    with pytest.raises(ValueError):
        _job(_export(tmp_path), model_id="_registered")


def test_the_jobs_fold_reaches_the_trainer(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """The fixture rows are all fold 0: a fold-1 job has nothing to train on."""
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(LocalTrainingRefused, match="training refused"):
        _run(conn, tmp_path, _job(export, fold=1), export)


@pytest.mark.parametrize("name", ["CON", "nul", "Com1", "lpt9"])
def test_windows_device_names_are_not_plain(tmp_path: Path, name: str) -> None:
    for ids in ((name, "1"), ("m", name)):
        with pytest.raises(ValueError, match="not a plain"):
            DiskModelArtifacts(tmp_path).directory(*ids)


def test_a_folder_that_cannot_be_made_is_a_refusal_and_not_removed(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A concurrent run made it after the existence check: it is that run's, left alone."""
    export = _export(tmp_path)
    _save_dataset(conn, export)
    target = tmp_path / "models" / "_registered" / "m04-lgbm" / "1"
    real_mkdir = Path.mkdir

    def racing(self: Path, *a: Any, **kw: Any) -> None:
        if self == target:
            real_mkdir(self, parents=True)
            (self / "card.json").write_text("other run", encoding="utf-8")
        real_mkdir(self, *a, **kw)

    monkeypatch.setattr(Path, "mkdir", racing)
    with pytest.raises(LocalTrainingRefused, match="cannot create"):
        _run(conn, tmp_path, _job(export), export)
    assert (target / "card.json").read_text(encoding="utf-8") == "other run"


def test_an_interrupt_after_registration_keeps_the_registered_files(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ModelLifecycle.propose_candidate

    def then_exit(self: ModelLifecycle, card: Any, **kw: Any) -> Any:
        real(self, card, **kw)
        raise SystemExit("interrupted after the commit")

    monkeypatch.setattr(ModelLifecycle, "propose_candidate", then_exit)
    export = _export(tmp_path)
    _save_dataset(conn, export)
    with pytest.raises(SystemExit):
        _run(conn, tmp_path, _job(export), export)
    assert ArtifactRegistry(conn).get("model", "m04-lgbm", "1") is not None
    assert DiskModelArtifacts(tmp_path / "models").files("m04-lgbm", "1") is not None


def test_the_lifecycle_can_promote_it_to_shadow_and_demo_as_autonomy_does(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """As `Autonomy` does (autonomy.py, one call with all of `policy.modes`): a SHADOW-only
    card would make every promotion under a DEMO policy refuse."""
    export = _export(tmp_path)
    _save_dataset(conn, export)
    _run(conn, tmp_path, _job(export), export)
    life = ModelLifecycle(conn, ArtifactRegistry(conn), DatasetStore(conn))
    approved = life.promote("m04-lgbm", "1", modes=[Mode.SHADOW, Mode.DEMO],
                            evidence_refs=["e:1"], policy_ref="policy:p@1",
                            approved_by=SYSTEM_ACTOR, approval_ref="autonomy:p@1")  # fmt: skip
    assert approved.allowed_modes == [Mode.SHADOW, Mode.DEMO]  # not narrowed to SHADOW
    with pytest.raises(LifecycleRefused, match="does not support"):
        life.promote("m04-lgbm", "1", modes=[Mode.LIVE], evidence_refs=["e:1"],
                     policy_ref="policy:p@1", approved_by=OWNER_ACTOR,
                     approval_ref="owner:1")  # fmt: skip

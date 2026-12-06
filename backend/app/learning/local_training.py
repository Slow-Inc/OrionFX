"""Train a model locally from a pinned job and register it (#159 slice 2; PRD #120).

The registered model is never the VM's: boosting one fold's five seeds at real size takes
one to two minutes here, worst case (`docs/research/m04-local-training/`, #159), so the
trusted artifact is built by trusted code from trusted inputs and a Colab return is only
a diagnostic (`colab_import.trusted_card`). `train_and_register`:
1. refuses no evidence refs, then a version already registered or already on disk;
2. refuses unless `code_commit` is the job's commit, the export's bytes are the job's
   `dataset_hash`, and `dataset_ref` names a registered dataset with that same content
   hash. `code_commit` is what the caller says ran; the CLI (`main`) reads it from the
   running checkout with `running_commit` (residuals in its docstring);
3. trains `job_config(job)` on the job's fold (`trainer.train`), builds the card (its
   supported modes are the trainer's: SHADOW and DEMO), writes `card.json` and `weights.json` under
   `<artifacts>/_registered/<model_id>/<version>/`, and proposes it as a candidate
   (`ModelLifecycle.propose_candidate`, which registers the card's manifest). A failure
   before the version is registered removes the files, so nothing is half-registered (an
   interrupt after the commit keeps them; a folder that cannot be made is left to its
   maker); a killed process can leave unregistered files, which never load (`load_model`
   and `load_for_evaluation` refuse a card with no registered manifest) and block that
   version until removed by hand.

The card's supported modes are a ceiling, not an approval: `Autonomy` promotes a
candidate to all of a certified policy's modes in one call (SHADOW and DEMO at most, ADR
0001), and `ModelLifecycle.promote` refuses any mode the registered card lacks, so a
SHADOW-only card could never be promoted under a policy that names DEMO. LIVE is never
among them, and only the owner approves it. (Corrected 2026-12-06: #243 forced SHADOW
only, a rule kept from the untrusted VM's card.)

`DiskModelArtifacts` is the `ModelArtifacts` port onto that directory. It reads only plain
names (the job's id pattern, no trailing dot) and returns the card, the weights bytes and
the reviewed adapter module, or None when the name is not plain, a file is missing or
unreadable, the card does not parse or it names another model or version (as the port's
contract: the autonomy loop records a refusal and goes on); the hashes are checked by
`load_model` / `load_for_evaluation`.
"""

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import lightgbm as lgb

from app.core.contracts import sha256_ref
from app.learning.autonomy import ModelFiles
from app.learning.colab_import import ImportRefused, job_config
from app.learning.colab_job import _ID, CODE_PATHS, JobSpec
from app.learning.colab_vm import CARD, WEIGHTS
from app.learning.lifecycle import DatasetStore, LifecycleRefused, ModelLifecycle
from app.learning.trainer import ADAPTER_MODULE, train
from app.prediction.card import ModelCard
from app.storage.db import connect, migrate
from app.storage.registry import ArtifactRegistry, UnknownSubject, split_ref

__all__ = [
    "CARD",
    "WEIGHTS",
    "DiskModelArtifacts",
    "LocalTrainingRefused",
    "app_module_files",
    "main",
    "read_rows",
    "running_commit",
    "train_and_register",
]

_NAME = re.compile(_ID)
_DEVICES = frozenset({"CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT")
                                                    for i in range(10))})  # fmt: skip
REGISTERED = "_registered"  # no job id starts with "_" (`_ID`), so no Colab copy lands here
BOUND_PATHS = (*CODE_PATHS, "migrations")  # the CLI also runs `migrate` from this checkout
log = logging.getLogger(__name__)


class LocalTrainingRefused(ValueError):
    """The job, its export or its dataset do not agree, or training refused."""


def _plain(name: str) -> str:
    stem = name.split(".")[0].upper()
    if not _NAME.fullmatch(name) or name.endswith(".") or stem in _DEVICES:  # Windows
        raise ValueError(f"{name!r} is not a plain model id or version")
    return name


class DiskModelArtifacts:
    """Registered models' card and weights on disk: `<root>/_registered/<model_id>/<version>/`,
    apart from `ColabRunner`'s `<root>/<model_id>/<version>/` copies of a VM's files."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def directory(self, model_id: str, version: str) -> Path:
        return self._root / REGISTERED / _plain(model_id) / _plain(version)

    def files(self, model_id: str, version: str) -> ModelFiles | None:
        """None, logged, for anything but a readable card of exactly this model and version."""
        try:
            folder = self.directory(model_id, version)
            card_path, weights_path = folder / CARD, folder / WEIGHTS
            if not (card_path.is_file() and weights_path.is_file()):
                return None
            card = ModelCard.model_validate_json(card_path.read_bytes())
            weights = weights_path.read_bytes()
        except (OSError, ValueError, RecursionError) as exc:  # not plain, unreadable, corrupt
            log.warning("M04: no model files for %s@%s: %s", model_id, version, exc)
            return None
        if (card.model_id, card.model_version) != (model_id, version):  # case-folding disks
            log.warning("M04: the card at %s@%s names %s", model_id, version, card.ref)
            return None
        return ModelFiles(card=card, weights=weights, module=ADAPTER_MODULE)


def _check_inputs(job: JobSpec, data: bytes, lifecycle: ModelLifecycle, *, dataset_ref: str,
                  code_commit: str) -> None:  # fmt: skip
    if code_commit != job.code_sha:
        raise LocalTrainingRefused(f"the code is commit {code_commit}, the job's is"
                                   f" {job.code_sha}")  # fmt: skip
    if sha256_ref(data) != job.dataset_hash:
        raise LocalTrainingRefused("the export's bytes are not the job's dataset_hash")
    try:
        dataset = lifecycle.datasets.get(*split_ref(dataset_ref))
    except UnknownSubject:
        dataset = None
    if dataset is None:
        raise LocalTrainingRefused(f"dataset {dataset_ref!r} is not registered")
    if dataset.content_hash != job.dataset_hash:
        raise LocalTrainingRefused(f"dataset {dataset_ref}'s content hash is not the job's"
                                   " dataset_hash")  # fmt: skip


def read_rows(data: bytes) -> list[dict[str, Any]]:
    """The export's rows, one JSON value per newline-terminated line. Not `str.splitlines`,
    which also breaks on U+2028, U+2029 and U+0085: `ensure_ascii=False` leaves those raw in
    a row's text."""
    rows = []
    for n, line in enumerate(data.split(b"\n"), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError) as exc:  # JSONDecodeError, UnicodeDecodeError
            raise LocalTrainingRefused(f"the export's row {n} is not JSON: {exc}") from None
        if not isinstance(row, dict):
            raise LocalTrainingRefused(f"the export's row {n} is not a JSON object")
        rows.append(row)
    return rows


def app_module_files() -> list[Path]:
    """The source file of every `app` module imported so far."""
    found = []
    for name, mod in list(sys.modules.items()):
        source = getattr(mod, "__file__", None)
        if (name == "app" or name.startswith("app.")) and isinstance(source, str):
            found.append(Path(source))
    return found


def running_commit(repo: Path, *, files: list[Path] | None = None) -> str:
    """The commit this process runs: `repo`'s HEAD, refused unless
    - `repo` is the checkout's top level (git reads pathspecs relative to `-C`, so a
      subdirectory would check nothing);
    - the checkout is clean in `BOUND_PATHS` (`colab_job.CODE_PATHS` and the `migrations`
      `main` applies; untracked included);
    - every imported `app` module (`files`, default `app_module_files()`) is a file of
      HEAD's tree in this checkout (not another checkout, not an ignored `.pyd` or `build/`
      copy), and every tracked file of the code paths hashes to HEAD's blob (`git status`
      hides a file marked assume-unchanged or skip-worktree).
    Residuals, not seen: edits, a checkout or a stash after the import; an `app` module
    first imported after this check (none on the training path today, which imports at
    module load); a stale `.pyc`
    whose header matches its source; third-party code shadowed through cwd or PYTHONPATH
    (the card records the lightgbm and numpy versions it ran)."""
    git = shutil.which("git")
    if git is None:
        raise LocalTrainingRefused("git is not on PATH")
    root = repo.resolve()

    def run(*args: str) -> str:
        done = subprocess.run([git, "-C", str(root), *args], capture_output=True, text=True)
        if done.returncode != 0:
            raise LocalTrainingRefused(f"git {args[0]} failed: {done.stderr.strip()[-300:]}")
        return done.stdout

    top = Path(run("rev-parse", "--show-toplevel").strip()).resolve()
    if top != root:
        raise LocalTrainingRefused(f"{repo} is not the checkout's top level {top}")
    status = run("status", "--porcelain", "--untracked-files=all", "--", *BOUND_PATHS)
    if status.strip():
        raise LocalTrainingRefused(f"the checkout is not clean in {', '.join(BOUND_PATHS)}:"
                                   f" {status.strip()[:300]}")  # fmt: skip
    head = run("rev-parse", "HEAD").strip()
    blobs = {}  # HEAD's blob per path: `git status` hides assume-unchanged/skip-worktree
    for entry in run("ls-tree", "-r", "-z", head, "--", *BOUND_PATHS).split("\0"):
        if entry:
            meta, path_text = entry.split("\t", 1)
            blobs[path_text] = meta.split()[2]
    modules = app_module_files() if files is None else files
    if not modules:
        raise LocalTrainingRefused("no app module is running: nothing to bind")
    for f in modules:
        path = f.resolve()
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else None
        if rel is None or rel not in blobs:
            raise LocalTrainingRefused(f"the running module {f} is not a tracked file of {root}")
    rels = sorted(blobs)  # every tracked file of the code paths, imported or not
    hashed = run("hash-object", "--", *rels).split()
    for rel, blob in zip(rels, hashed, strict=True):
        if blobs[rel] != blob:
            raise LocalTrainingRefused(f"{rel} is not HEAD's")
    return head


def train_and_register(
    job: JobSpec,
    export: Path,
    *,
    dataset_ref: str,
    code_commit: str,
    lifecycle: ModelLifecycle,
    artifacts: Path,
    evidence_refs: list[str],
) -> ModelCard:
    """Train the job's model here and register it as a candidate; returns its card."""
    if not evidence_refs:  # the card refuses it, but only after training
        raise LocalTrainingRefused("a candidate needs evidence refs")
    try:
        target = DiskModelArtifacts(artifacts).directory(job.model_id, job.model_version)
    except ValueError as exc:
        raise LocalTrainingRefused(str(exc)) from None
    if target.exists() or lifecycle.registry.get("model", job.model_id, job.model_version):
        raise LocalTrainingRefused(f"model {job.model_id}@{job.model_version} already exists")
    try:
        data = export.read_bytes()
    except OSError as exc:
        raise LocalTrainingRefused(f"the export cannot be read: {exc}") from None
    _check_inputs(job, data, lifecycle, dataset_ref=dataset_ref, code_commit=code_commit)
    try:
        config = job_config(job)
        rows = read_rows(data)
        model = train(rows, config, fold=job.fold, dataset_ref=dataset_ref,
                      code_commit=code_commit)  # fmt: skip
    except (ImportRefused, ValueError, KeyError, TypeError, lgb.basic.LightGBMError) as exc:
        raise LocalTrainingRefused(f"training refused: {exc}") from None
    card = model.card(model_id=job.model_id, model_version=job.model_version,
                      evidence_refs=evidence_refs)  # fmt: skip
    try:  # not removed on failure: a concurrent run may have made it after the check
        target.mkdir(parents=True)
    except OSError as exc:
        raise LocalTrainingRefused(f"cannot create {target}: {exc}") from None
    try:
        (target / WEIGHTS).write_bytes(model.weights)
        (target / CARD).write_text(card.model_dump_json(), encoding="utf-8")
        lifecycle.propose_candidate(card, dataset_refs=[dataset_ref])
    except BaseException as exc:
        if lifecycle.registry.get("model", job.model_id, job.model_version) is None:
            shutil.rmtree(target, ignore_errors=True)  # kept once registered (an interrupt)
        if isinstance(exc, LifecycleRefused):
            raise LocalTrainingRefused(f"the candidate is refused: {exc}") from None
        raise
    return card


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.learning.local_training")
    parser.add_argument("job", type=Path, help="the pinned job spec (colab_job.JobSpec)")
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--dataset-ref", required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--artifacts", type=Path, default=Path("models"))
    parser.add_argument("--evidence", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        job = JobSpec.model_validate_json(args.job.read_bytes())
    except (OSError, ValueError) as exc:
        print(f"REFUSED: {args.job} is not a valid job spec: {exc}", file=sys.stderr)
        return 2
    try:  # before the DB is created or migrated
        commit = running_commit(args.repo)
        if commit != job.code_sha:
            raise LocalTrainingRefused(f"the code is commit {commit}, the job's is"
                                       f" {job.code_sha}")  # fmt: skip
    except LocalTrainingRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    conn = connect(args.db)
    try:
        migrate(conn)
        lifecycle = ModelLifecycle(conn, ArtifactRegistry(conn), DatasetStore(conn))
        card = train_and_register(job, args.export, dataset_ref=args.dataset_ref,
                                  code_commit=commit, lifecycle=lifecycle,
                                  artifacts=args.artifacts,
                                  evidence_refs=args.evidence)  # fmt: skip
    except LocalTrainingRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()
    print(f"registered candidate {card.ref} ({card.content_hash})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The trusted card of a Colab-trained model (#159; PRD #120).

The VM is untrusted (`colab_runner.verify_return`): its `card.json` may not claim
calibration, evidence or validation metrics, and its cutoff, feature ranges and training
record are only what it says. So the card a VM's return is judged by is rebuilt here,
by trusted local code, from three inputs, never from the VM's card (it is compared, never
registered: see below):
- the weights file the runner verified (`m04.lightgbm.v1`, read as plain JSON);
- the job, as the local `run.json` records it: the config, seeds, fold and commit the job
  pinned, which the weights must name exactly; and
- the pinned dataset the job named (its rows; the caller checks the file against the
  job's `dataset_hash` and resolves its `dataset_ref`).

`trusted_card` refits the temperature and recomputes, on the job's fold, the validation
metrics on the calibration slice, the training cutoff (the latest label read) and the
feature ranges; it runs the trainer's leak checks. A stated value the rows do not give
back is refused, not replaced (the weights' hash pins their bytes).

**What this proves, and what it does not.** It proves the weights are self-consistent,
are the job's config, seeds, fold and commit, and that the card's numbers are computed
locally on that fold. It cannot prove which rows the boosters were trained on: boosters
fitted on later data, or on the calibration slice itself, would pass, with an understated
cutoff and in-sample "validation" metrics. Nothing computed from the weights can show
that. Likewise for hyperparameters: each booster's recorded parameters must be the job
config's and its trees must fit the config's leaves and rounds, but parameters that leave
no mark on the trees (regularisation, sampling) are only as true as that record. So these
metrics are as-if fold k, and a promotion input must not rest on scoring
this model over history it could have seen (#159, residual; the registration slice
answers it before anything registers).

**A diagnostic, never a registration path.** A VM's card or weights are never
registered: `local_training.train_and_register` trains the registered model locally from
the pinned job (#159 slice 2). `trusted_card` checks a Colab return against that job, so a
VM run can be compared with the local one; `dataset_ref` here is the caller's.
"""

import json
import math
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import lightgbm as lgb
import numpy as np
from numpy.typing import NDArray

from app.core.contracts import ParameterBound, sha256_ref
from app.core.enums import Mode
from app.learning import trainer
from app.learning.colab_job import JobSpec
from app.learning.evaluation import class_prior, fold_report, log_loss
from app.learning.trainer import LightGBMConfig, TrainedModel, examples, uniqueness
from app.prediction.adapters import lightgbm_native as adapter
from app.prediction.card import BASELINE_BRIER, BRIER, ModelCard, TrainingRecord

__all__ = ["ImportRefused", "job_config", "trusted_card"]

LOSS_EPSILON = 1e-9
"""[PROPOSED] How far the weighted log loss on the calibration slice at the stated
temperature may exceed the loss at the locally refitted one. The loss is flat at its
minimum, so comparing losses, not temperatures, is meant to tolerate a different BLAS or
CPU on the VM. That is a guess: the value is not calibrated, because no real Colab return
exists yet (#159), and the tests perturb T on one machine only."""


TEMPERATURE_RANGE = (0.05, 20.0)
"""The open range of T the trainer can fit (`_fit_temperature` searches 1/T in [0.05, 20]
and refuses an optimum on an edge). A stated T outside it was not fitted by the trainer;
a tiny one would also overflow `calibrate` to NaN."""


class ImportRefused(ValueError):
    """The weights are not the job's model on the named dataset, or are malformed."""


def job_config(job: JobSpec) -> LightGBMConfig:
    """The trainer config a job pins: its `config` with its `seeds` (the one mapping the
    Colab entrypoint and this import share)."""
    if "seeds" in job.config:
        raise ImportRefused("the job's config carries seeds; they are the job's `seeds`")
    try:
        return LightGBMConfig.model_validate({**job.config, "seeds": job.seeds})
    except ValueError as exc:
        raise ImportRefused(f"the job's config is not a LightGBMConfig: {exc}") from None


def _parse(weights: bytes) -> dict[str, Any]:
    try:
        w = json.loads(weights)
    except (ValueError, RecursionError) as exc:
        raise ImportRefused(f"the weights are not JSON: {exc}") from None
    if not isinstance(w, dict) or w.get("format") != adapter.FORMAT:
        raise ImportRefused(f"the weights are not {adapter.FORMAT}")
    return w


def _record(w: dict[str, Any], job: JobSpec, dataset_ref: str) -> TrainingRecord:
    try:
        record = TrainingRecord.model_validate(w["training"])
    except (KeyError, ValueError) as exc:
        raise ImportRefused(f"the weights carry no valid training record: {exc}") from None
    if record.dataset_ref != dataset_ref:
        raise ImportRefused(f"the weights name dataset {record.dataset_ref!r}, the job"
                            f" {dataset_ref!r}")  # fmt: skip
    if record.code_commit != job.code_sha:
        raise ImportRefused(f"the weights name commit {record.code_commit!r}, the job"
                            f" {job.code_sha!r}")  # fmt: skip
    if record.fold != job.fold:
        raise ImportRefused(f"the weights name fold {record.fold}, the job {job.fold}")
    return record


def _config(w: dict[str, Any], record: TrainingRecord, job: JobSpec) -> LightGBMConfig:
    raw = w.get("config")
    if not isinstance(raw, dict) or adapter.config_hash(raw) != record.config_hash:
        raise ImportRefused("the config is not the one the training record's hash names")
    config = job_config(job)
    if raw != config.as_json or record.seeds != config.seeds:
        raise ImportRefused("the weights' config or seeds are not the job's config")
    for ok, what in (
        (w.get("classes") == list(adapter.CLASSES), "class order"),
        (w.get("features") == config.features, "features"),
        (w.get("label_version") == config.label_version, "label version"),
        (w.get("feature_schema") == config.feature_schema, "feature schema"),
    ):  # checked before any booster scores a row in that order
        if not ok:
            raise ImportRefused(f"the weights' header: {what} is not the job config's")
    return config


def _boosters(w: dict[str, Any], config: LightGBMConfig) -> tuple[lgb.Booster, ...]:
    listed = w.get("boosters")
    if not isinstance(listed, list) or not all(isinstance(b, dict) for b in listed):
        raise ImportRefused("the boosters are not a list of objects")
    if [b.get("seed") for b in listed] != config.seeds:
        raise ImportRefused(f"one booster per seed of the config {config.seeds}, in order")
    out = []
    for b in listed:
        seed, text = b.get("seed"), b.get("model")
        try:
            digest = sha256_ref(text.encode()) if isinstance(text, str) else None
        except UnicodeError:
            digest = None
        if digest is None or digest != b.get("sha256"):
            raise ImportRefused(f"booster seed {seed} is not the one its hash names")
        try:
            booster = lgb.Booster(model_str=text)
            shape = (booster.num_feature(), booster.num_model_per_iteration())
        except lgb.basic.LightGBMError as exc:
            raise ImportRefused(f"booster seed {seed} does not parse: {exc}") from None
        if shape != (len(config.features), len(adapter.CLASSES)):  # before it ever predicts
            raise ImportRefused(f"booster seed {seed} does not score 3 classes of the config's"
                                f" {len(config.features)} features")  # fmt: skip
        _check_trained_as(booster, config, seed)
        out.append(booster)
    return tuple(out)


_RECORDED = ("objective", "num_class", "num_leaves", "max_depth", "min_data_in_leaf",
             "learning_rate", "feature_fraction", "bagging_fraction", "bagging_freq",
             "lambda_l2", "max_bin", "seed")  # fmt: skip
"""The training parameters LightGBM writes into a booster's text (`parameters:`)."""


def _check_trained_as(booster: lgb.Booster, config: LightGBMConfig, seed: Any) -> None:
    """The booster's own parameter record must be `config.params(seed)`, and its trees
    must fit inside the config's leaves and rounds. The record is text the VM wrote, so
    the structure check is the part a forged record cannot pass; parameters that leave no
    mark on the trees (regularisation, sampling) stay unproven (module docstring)."""
    want = config.params(seed)
    got = booster.params
    off = [k for k in _RECORDED
           if not (got.get(k) == want[k] or (isinstance(want[k], float)
                   and isinstance(got.get(k), (int, float))
                   and math.isclose(float(got[k]), want[k], rel_tol=1e-9)))]  # fmt: skip
    if off:
        raise ImportRefused(f"booster seed {seed}: its recorded training parameters {off}"
                            " are not the job config's")  # fmt: skip
    try:
        trees = booster.dump_model()["tree_info"]
    except (lgb.basic.LightGBMError, KeyError, TypeError) as exc:
        raise ImportRefused(f"booster seed {seed} cannot be inspected: {exc}") from None
    if any(t.get("num_leaves", 0) > config.num_leaves for t in trees):
        raise ImportRefused(f"booster seed {seed} has a tree with more leaves than the job"
                            f" config's num_leaves {config.num_leaves}")  # fmt: skip
    if len(trees) > config.num_boost_round * len(adapter.CLASSES):
        raise ImportRefused(f"booster seed {seed} has more trees than the job config's"
                            f" {config.num_boost_round} rounds")  # fmt: skip


def _temperature(w: dict[str, Any]) -> float:
    raw = w.get("temperature")
    try:
        if not isinstance(raw, str):
            raise TypeError
        parsed = Decimal(raw)
        if not parsed.is_finite():
            raise TypeError
        t = float(parsed)
    except (TypeError, ValueError, InvalidOperation):
        raise ImportRefused(f"the temperature {raw!r} is not a decimal string") from None
    if not (TEMPERATURE_RANGE[0] < t < TEMPERATURE_RANGE[1]):
        raise ImportRefused(f"the temperature {raw!r} is outside the trainer's search range"
                            f" {TEMPERATURE_RANGE}")  # fmt: skip
    return t


def _check_temperature(stated: float, cal_probs: NDArray[np.float64],
                       y: NDArray[np.int64], w: NDArray[np.float64]) -> None:  # fmt: skip
    try:
        refit = trainer._fit_temperature(cal_probs, y, w)
    except trainer.TrainingRefused as exc:
        raise ImportRefused(f"the temperature cannot be refitted: {exc}") from None
    at_stated = log_loss(adapter.calibrate(cal_probs, stated), y, w)
    at_refit = log_loss(adapter.calibrate(cal_probs, refit), y, w)
    if not (math.isfinite(at_stated) and math.isfinite(at_refit)):  # fail closed on NaN
        raise ImportRefused(f"the calibration slice's log loss is not finite ({at_stated},"
                            f" {at_refit})")  # fmt: skip
    if at_stated - at_refit > LOSS_EPSILON:
        raise ImportRefused(f"the temperature {stated!r} is not the calibration slice's"
                            f" (refit {refit!r}; log loss {at_stated} > {at_refit})")  # fmt: skip


def trusted_card(
    weights: bytes,
    rows: list[dict[str, Any]],
    *,
    job: JobSpec,
    dataset_ref: str,
    evidence_refs: list[str],
) -> ModelCard:
    """The card to register for `weights`, every stated number recomputed from `rows` (the
    job's pinned dataset, `dataset_ref`). Raises `ImportRefused` if the weights are not the
    job's config, seeds, fold and commit, or disagree with the rows."""
    w = _parse(weights)
    record = _record(w, job, dataset_ref)
    config = _config(w, record, job)
    boosters = _boosters(w, config)
    temperature = _temperature(w)
    fold = job.fold
    try:
        tr = examples(rows, config, "train", fold=fold)
        cal = examples(rows, config, "validation", fold=fold)
        if not len(tr) or not len(cal):
            raise ImportRefused(f"the dataset has no labelled train or validation rows in"
                                f" fold {fold}")  # fmt: skip
        trainer._check_leaks(tr, config)
        fit, stop = trainer._inner_split(tr, config.inner_validation_fraction)
    except ImportRefused:
        raise
    except trainer.LeakSuspected as exc:
        raise ImportRefused(f"the leak checks refuse the job's rows: {exc}") from None
    except trainer.TrainingRefused as exc:
        raise ImportRefused(
            f"the fold's train rows cannot split for early stopping: {exc}"
        ) from None
    except (ValueError, KeyError, TypeError) as exc:
        raise ImportRefused(f"the dataset rows do not read as the job's config: {exc}") from None
    w_cal = uniqueness(cal.start, cal.end)
    try:
        cal_probs = adapter.seed_probs(boosters, cal.x)
    except lgb.basic.LightGBMError as exc:
        raise ImportRefused(f"the boosters fail to score the calibration slice: {exc}") from None
    if not np.isfinite(cal_probs).all():
        raise ImportRefused("the boosters score the calibration slice to non-finite values")
    _check_temperature(temperature, cal_probs, cal.y, w_cal)

    # The trainer's cutoff rule (`train`), duplicated: `trainer.py` is pinned for protocol
    # v3, so the shared helper waits for V3_COMMIT; the parity test guards the copy.
    cutoff = max(datetime.fromisoformat(r["barrier_labels"][config.label]["available_at"])
                 for r in rows
                 if (trainer._in_part(r, "train", fold) or trainer._in_part(r, "validation", fold))
                 and r["barrier_labels"].get(config.label) is not None
                 and None not in (r["features"].get(k) for k in config.features))  # fmt: skip
    if w.get("training_cutoff") != cutoff.isoformat():
        raise ImportRefused(f"the training cutoff {w.get('training_cutoff')!r} is not the"
                            f" latest label read, {cutoff.isoformat()}")  # fmt: skip

    prior = class_prior(tr.y)
    report = fold_report(adapter.calibrate(cal_probs, temperature), cal.y, prior, w_cal)
    if not all(map(math.isfinite, (report.brier, report.baseline_brier, report.log_loss))):
        raise ImportRefused("the recomputed validation metrics are not finite")
    both = np.concatenate([fit.x, stop.x, cal.x])
    dec = trainer._dec
    model = TrainedModel(
        config=config, weights=weights, temperature=temperature, training_cutoff=cutoff,
        training=record,
        validation={BRIER: dec(report.brier), BASELINE_BRIER: dec(report.baseline_brier),
                    "log_loss": dec(report.log_loss), "n_eff": dec(float(w_cal.sum()))},
        feature_ranges={k: ParameterBound(low=dec(float(both[:, j].min())) - Decimal("1e-6"),
                                          high=dec(float(both[:, j].max())) + Decimal("1e-6"))
                        for j, k in enumerate(config.features)},
        train_prior=prior, boosters=boosters,
    )  # fmt: skip
    card = model.card(model_id=job.model_id, model_version=job.model_version,
                      evidence_refs=evidence_refs).model_copy(
        update={"supported_modes": [Mode.SHADOW]})  # fmt: skip
    try:
        adapter.build(card, weights)
    except ValueError as exc:
        raise ImportRefused(f"the adapter refuses the rebuilt card: {exc}") from None
    return card

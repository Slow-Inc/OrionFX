"""The M04 LightGBM trainer (#130): multiclass on the train split, purged early stopping,
seed averaging, temperature on the later validation split, a native artifact whose card
records how it was made, and leak checks before anything fits."""

import ast
import json
import math
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pytest
from tests.support import training_rows
from tests.support.training_rows import FEATURES, TINY

from app.core.bet import LABEL_VERSION
from app.learning import trainer
from app.learning.evaluation import class_prior, fold_report, mda
from app.learning.labels import barrier_label_version
from app.learning.trainer import LeakSuspected, TrainedModel, examples, train, uniqueness
from app.prediction.adapters import lightgbm_native
from app.prediction.card import BRIER
from app.prediction.transforms import TRANSFORM_SCHEMA

D_REF = training_rows.DATASET_REF


def _trained() -> TrainedModel:
    return training_rows.trained()


def _bundle(model: TrainedModel) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(model.weights)
    return result


def test_it_learns_a_calibrated_three_class_model_that_beats_the_train_prior() -> None:
    model = _trained()
    card = model.card(model_id="m04-lgbm", model_version="1", evidence_refs=[f"dataset:{D_REF}"])
    assert card.calibrated and card.skill > 0
    assert card.label_version == LABEL_VERSION and card.feature_schema == TRANSFORM_SCHEMA
    assert card.required_features == FEATURES and card.artifact_hash == trainer.adapter_hash()
    p = model.predict_proba(np.array([[2.0, 0.0], [-2.0, 0.0]]))
    assert p[0, 0] > p[0, 1] and p[1, 1] > p[1, 0]
    assert np.allclose(p.sum(axis=1), 1)


def test_the_card_records_dataset_config_seeds_libraries_and_commit() -> None:
    model = _trained()
    rec = model.card(model_id="m", model_version="1", evidence_refs=["x"]).training
    assert rec is not None
    assert rec.dataset_ref == D_REF and rec.seeds == TINY.seeds and rec.code_commit == "test"
    assert rec.libraries["lightgbm"] == lgb.__version__
    assert rec.config_hash == lightgbm_native.config_hash(TINY.as_json)
    other = TINY.model_copy(update={"num_leaves": 5})
    assert lightgbm_native.config_hash(other.as_json) != rec.config_hash


def test_boosters_are_native_text_one_per_seed_and_the_seeds_differ() -> None:
    boosters = _bundle(_trained())["boosters"]
    assert [b["seed"] for b in boosters] == TINY.seeds
    assert all(b["model"].startswith("tree\n") for b in boosters)
    assert len({b["model"] for b in boosters}) == len(boosters)


def test_the_temperature_is_fitted_and_is_not_one() -> None:
    model = _trained()
    assert model.temperature > 0 and abs(model.temperature - 1) > 0.01
    assert float(_bundle(model)["temperature"]) == model.temperature


def test_a_model_that_is_confidently_wrong_on_the_calibration_slice_is_refused() -> None:
    """The temperature would run to its search edge: no calibrated claim is possible."""
    wrong = np.tile([0.9, 0.05, 0.05], (1, 50, 1))
    y = np.ones(50, dtype=np.int64)
    with pytest.raises(ValueError, match="search edge"):
        trainer._fit_temperature(wrong, y, np.ones(50))


def test_the_training_cutoff_is_the_latest_label_read_in_train_or_validation() -> None:
    rows = training_rows.rows()
    known = [datetime.fromisoformat(r["barrier_labels"]["H1x1"]["available_at"]) for r in rows
             if training_rows.part(r) in ("train", "validation")]  # fmt: skip
    assert _trained().training_cutoff == max(known)


def test_training_is_reproducible() -> None:
    again = train(training_rows.rows(), TINY, dataset_ref=D_REF, code_commit="test")
    assert again.weights == _trained().weights


def test_nothing_after_the_validation_split_is_read() -> None:
    """Trailing only: rewriting every holdout row (labels and features) changes nothing."""
    rows = training_rows.rows()
    for r in rows:
        if training_rows.part(r) == "holdout":
            r["features"] = {k: "9.0" for k in FEATURES}
            r["barrier_labels"]["H1x1"]["outcome"] = "UP"
    model = train(rows, TINY, dataset_ref=D_REF, code_commit="test")
    assert model.weights == _trained().weights
    assert np.array_equal(model.train_prior, class_prior(examples(rows, TINY, "train").y))


def test_a_feature_built_from_the_label_is_refused() -> None:
    """The future-feature canary: a transform key overwritten with the label itself."""
    rows = training_rows.rows()
    for r in rows:
        r["features"]["M15.log_return"] = str(
            lightgbm_native.CLASSES.index(r["barrier_labels"]["H1x1"]["outcome"])
        )
    canary = TINY.model_copy(update={"features": [*FEATURES, "M15.log_return"]})
    with pytest.raises(LeakSuspected, match=r"M15\.log_return"):
        train(rows, canary, dataset_ref=D_REF, code_commit="test")


def test_a_feature_that_is_not_an_m04_transform_is_refused() -> None:
    rows = training_rows.rows()
    for r in rows:
        r["features"]["close_next"] = "1"
    with pytest.raises(LeakSuspected, match="close_next"):
        train(rows, TINY.model_copy(update={"features": [*FEATURES, "close_next"]}),
              dataset_ref=D_REF, code_commit="test")  # fmt: skip


def test_rows_of_another_label_or_feature_schema_are_refused() -> None:
    rows = training_rows.rows()
    rows[0]["barrier_labels"]["H1x1"]["label_version"] = "m07.labels.tb.v1"
    with pytest.raises(ValueError, match="labelled"):
        examples(rows, TINY, "train")
    rows = training_rows.rows()
    rows[0]["feature_schema"] = "m02.features.v2"
    with pytest.raises(ValueError, match="m02"):
        examples(rows, TINY, "train")


def test_uniqueness_is_one_over_concurrency_averaged_over_the_span() -> None:
    start = np.array([0.0, 10.0, 20.0, 30.0])
    alone = uniqueness(start, start + 5)
    assert np.allclose(alone, 1)
    # Each label spans two sample times; neighbours share one.
    chained = uniqueness(start, start + 15)
    assert np.allclose(chained, [0.75, 0.5, 0.5, 0.5])


def test_the_early_stopping_slice_is_purged_of_labels_still_open_at_its_start() -> None:
    tr = examples(training_rows.rows(), TINY, "train")
    fit, stop = trainer._inner_split(tr, 0.15)
    assert fit.end.max() <= stop.start.min()
    assert len(fit) + len(stop) < len(tr)  # some rows straddling the cut were dropped


def test_no_class_rebalancing() -> None:
    params = TINY.params(1)
    assert params["objective"] == "multiclass"
    assert not {"is_unbalance", "class_weight", "scale_pos_weight"} & set(params)


def test_fold_metrics_score_against_the_train_fold_prior_and_mda_finds_the_signal() -> None:
    model = _trained()
    hold = examples(training_rows.rows(), TINY, "holdout")
    report = fold_report(model.predict_proba(hold.x), hold.y, model.train_prior,
                         uniqueness(hold.start, hold.end))  # fmt: skip
    assert report.brier < report.baseline_brier and report.brier_skill > 0
    assert 0 <= report.ece < 0.2 and report.n == len(hold) and report.n_eff < report.n
    assert {b.cls for b in report.reliability} == {0, 1, 2}
    importance = mda(model.predict_proba, hold.x, hold.y, FEATURES)
    assert importance[FEATURES[0]] > 0.05 > abs(importance[FEATURES[1]])


def test_no_pickle_anywhere_in_training_or_loading() -> None:
    """Neither module imports a deserialiser that can run code, nor reads a booster from a
    file or pickle state: boosters come only from `model_str` text."""
    banned_modules = {"pickle", "joblib", "marshal", "dill", "shelve", "cloudpickle"}
    banned_names = {"model_file", "__setstate__", "__getstate__", "loads_pickle"}
    for module in (trainer, lightgbm_native):
        tree = ast.parse(Path(module.__file__ or "").read_text(encoding="utf-8"))
        imported = {a.name.split(".")[0] for n in ast.walk(tree)
                    if isinstance(n, ast.Import | ast.ImportFrom)
                    for a in (n.names if isinstance(n, ast.Import) else
                              [ast.alias(n.module or "")])}  # fmt: skip
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names |= {k.arg for n in ast.walk(tree) if isinstance(n, ast.Call)
                  for k in n.keywords if k.arg}  # fmt: skip
        assert not imported & banned_modules, module.__name__
        assert not names & banned_names, module.__name__


def test_only_the_chosen_folds_rows_are_read() -> None:
    """Walk-forward export (#128): a row trains or calibrates only in the folds it lists.
    Rows of another fold, and development rows in no fold (purged), change nothing."""
    rows = training_rows.rows()
    noise = [{**r, "folds": {"train": [1], "test": [1]},
              "features": {k: "9.0" for k in FEATURES}} for r in rows[:500]]  # fmt: skip
    model = train([*rows, *noise], TINY, dataset_ref=D_REF, code_commit="test")
    assert model.weights == _trained().weights
    with pytest.raises(ValueError, match="train and validation rows"):
        train(rows, TINY, fold=1, dataset_ref=D_REF, code_commit="test")


def test_the_card_records_the_fold_it_was_trained_on() -> None:
    assert _trained().card(model_id="m", model_version="1", evidence_refs=["e"]).training.fold == 0
    moved = [{**r, "folds": {k: [1] if v else [] for k, v in r["folds"].items()}}
             for r in training_rows.rows()]  # fmt: skip
    model = train(moved, TINY, fold=1, dataset_ref=D_REF, code_commit="test")
    assert model.card(model_id="m", model_version="1", evidence_refs=["e"]).training.fold == 1


def test_a_model_that_is_right_but_far_too_timid_is_refused_too() -> None:
    """The other edge: near-uniform outputs on a slice they rank perfectly want T -> 0."""
    timid = np.tile([0.34, 0.33, 0.33], (1, 50, 1))
    with pytest.raises(ValueError, match="search edge"):
        trainer._fit_temperature(timid, np.zeros(50, dtype=np.int64), np.ones(50))


def test_purged_development_rows_are_never_read() -> None:
    """A development row in no fold (purged or embargoed by the export) changes nothing."""
    rows = training_rows.rows()
    purged = [{**r, "folds": {"train": [], "test": []}, "features": {k: "9.0" for k in FEATURES},
               "barrier_labels": {"H1x1": {**r["barrier_labels"]["H1x1"], "outcome": "UP"}}}
              for r in rows[:500]]  # fmt: skip
    model = train([*rows, *purged], TINY, dataset_ref=D_REF, code_commit="test")
    assert model.weights == _trained().weights


def test_the_validation_metrics_are_weighted_as_the_temperature_was_fitted() -> None:
    """One weighting for the fit and the stated metrics: uniqueness, as `n_eff` says."""
    model = _trained()
    cal = examples(training_rows.rows(), TINY, "validation")
    w = uniqueness(cal.start, cal.end)
    report = fold_report(model.predict_proba(cal.x), cal.y, model.train_prior, w)
    assert float(model.validation[BRIER]) == pytest.approx(report.brier, abs=1e-6)


def test_a_perfect_climatology_gives_no_skill_rather_than_a_crash() -> None:
    """Every label one class and a prior that says so: Brier(baseline) is 0."""
    y = np.zeros(4, dtype=np.int64)
    p = np.tile([1.0, 0.0, 0.0], (4, 1))
    report = fold_report(p, y, np.array([1.0, 0.0, 0.0]))
    assert report.baseline_brier == 0 and math.isnan(report.brier_skill)


def test_the_boosters_are_fitted_with_the_uniqueness_weights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fit and early-stop datasets LightGBM gets carry the uniqueness weights."""
    seen: list[object] = []
    real = trainer.lgb.Dataset

    def spy(*a: object, **k: object) -> object:
        seen.append(k.get("weight"))
        return real(*a, **k)

    monkeypatch.setattr(trainer.lgb, "Dataset", spy)
    train(training_rows.rows(), TINY, dataset_ref=D_REF, code_commit="test")
    tr = examples(training_rows.rows(), TINY, "train")
    fit, stop = trainer._inner_split(tr, TINY.inner_validation_fraction)
    expected = [uniqueness(fit.start, fit.end), uniqueness(stop.start, stop.end)]
    assert len(seen) == 2 * len(TINY.seeds)  # fit and early-stop, once per seed
    for i, w in enumerate(seen):
        assert isinstance(w, np.ndarray) and np.array_equal(w, expected[i % 2])


def test_the_cutoff_counts_only_labels_the_model_read() -> None:
    """A row skipped for a missing feature was never read, so its label cannot move the cutoff."""
    rows = training_rows.rows()
    skipped = next(r for r in reversed(rows) if training_rows.part(r) == "validation")
    skipped["features"] = {FEATURES[0]: None, FEATURES[1]: "0.0"}
    skipped["barrier_labels"]["H1x1"]["available_at"] = "2030-01-01T00:00:00+00:00"
    model = train(rows, TINY, dataset_ref=D_REF, code_commit="test")
    assert model.training_cutoff < datetime(2030, 1, 1, tzinfo=UTC)


def test_the_class_prior_is_weighted_when_weights_are_given() -> None:
    prior = class_prior(np.array([0, 1]), np.array([3.0, 1.0]))
    assert np.allclose(prior, [0.75, 0.25, 0.0])


def test_a_config_trains_on_its_own_barrier_width_label_and_refuses_another() -> None:
    """Protocol v2 labels at a wider barrier (#132): the config names the label version,
    so rows labelled at another k are refused rather than mixed in."""
    wide = barrier_label_version(Decimal("5.5"))
    assert wide == f"{LABEL_VERSION}.k550"
    rows = training_rows.rows()
    for r in rows:
        for lab in r["barrier_labels"].values():
            if lab is not None:
                lab["label_version"] = wide
    with pytest.raises(ValueError, match="labelled"):
        examples(rows, TINY, "train")
    cfg = TINY.model_copy(update={"label_version": wide})
    assert len(examples(rows, cfg, "train")) > 0
    model = train(rows, cfg, dataset_ref=D_REF, code_commit="test")
    assert model.card(model_id="m", model_version="1", evidence_refs=["x"]).label_version == wide


def test_the_default_label_version_leaves_the_config_hash_unchanged() -> None:
    """A config from before `label_version` existed hashes as it did (run-log N, #132)."""
    assert "label_version" not in TINY.as_json
    wide = TINY.model_copy(update={"label_version": barrier_label_version(Decimal("5.5"))})
    assert wide.as_json["label_version"] == f"{LABEL_VERSION}.k550"
    assert lightgbm_native.config_hash(wide.as_json) != lightgbm_native.config_hash(TINY.as_json)


@pytest.mark.parametrize(
    ("k", "version"),
    [("1", LABEL_VERSION), ("1.0", LABEL_VERSION), ("5.5", f"{LABEL_VERSION}.k550"),
     ("0.5", f"{LABEL_VERSION}.k050"), ("10", f"{LABEL_VERSION}.k1000")],
)  # fmt: skip
def test_barrier_label_versions_name_k_in_hundredths(k: str, version: str) -> None:
    assert barrier_label_version(Decimal(k)) == version


@pytest.mark.parametrize("k", ["0", "-1", "1.125", "Infinity", "NaN"])
def test_a_barrier_width_that_is_not_a_positive_finite_hundredth_is_refused(k: str) -> None:
    with pytest.raises(ValueError):
        barrier_label_version(Decimal(k))


# --- m04.transforms.v2 (#223) ---------------------------------------------------------------

CROSS_TINY = training_rows.CROSS_TINY


def test_a_config_with_a_cross_feature_trains_as_v2_on_v2_rows() -> None:
    from app.prediction.cross_market import CROSS_SCHEMA

    m = train(training_rows.cross_rows(), CROSS_TINY, dataset_ref=D_REF, code_commit="test")
    card = m.card(model_id="m", model_version="1", evidence_refs=["x02:run:t"])
    assert card.feature_schema == json.loads(m.weights)["feature_schema"] == CROSS_SCHEMA
    assert card.required_features == CROSS_TINY.features


def test_a_cross_feature_on_v1_rows_is_refused() -> None:
    rows = training_rows.rows()
    for r in rows:
        r["features"][training_rows.CROSS_FEATURE] = "0.1"  # present, but the rows are v1
    with pytest.raises(ValueError, match=r"m04\.transforms\.v1"):
        examples(rows, CROSS_TINY, "train")


def test_a_v1_config_reads_v2_rows_and_stays_v1() -> None:
    """B0 on the cross arm's rows (#214 declaration 2): v2 rows hold every v1 feature."""
    m = train(training_rows.cross_rows(), TINY, dataset_ref=D_REF, code_commit="test")
    card = m.card(model_id="m", model_version="1", evidence_refs=["x02:run:t"])
    assert card.feature_schema == json.loads(m.weights)["feature_schema"] == TRANSFORM_SCHEMA
    plain = examples(training_rows.rows(), TINY, "train")
    assert np.array_equal(examples(training_rows.cross_rows(), TINY, "train").x, plain.x)


def test_an_unknown_cross_key_is_refused() -> None:
    rows = training_rows.cross_rows()
    for r in rows:
        r["features"]["X.USDJPY.H1.log_return"] = "0.1"
    bad = TINY.model_copy(update={"features": [*FEATURES, "X.USDJPY.H1.log_return"]})
    with pytest.raises(LeakSuspected, match="USDJPY"):
        train(rows, bad, dataset_ref=D_REF, code_commit="test")


def test_regression_225_a_v1_configs_hash_and_json_are_unchanged_by_the_v2_schema() -> None:
    """`feature_schema` is derived, never serialized: a v1 config hashes as it did on main
    before #224 (fe6f7702..., measured there), so a v1 artifact keeps its identity."""
    assert "feature_schema" not in TINY.as_json
    assert lightgbm_native.config_hash(TINY.as_json) == (
        "sha256:fe6f77023b984ea6865bd49401e9b46b1abb83a1d8466762b156460fd5f687a0"
    )
    assert TINY.feature_schema == TRANSFORM_SCHEMA

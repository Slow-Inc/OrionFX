"""A Colab-trained model's card is rebuilt by trusted local code (#159): from the verified
weights, the job as the local `run.json` records it, and the pinned dataset, never from
the VM's card. The validation metrics, cutoff, feature ranges and calibration are
recomputed here; the config, seeds, fold and commit must be the job's."""

import functools
import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from tests.support import training_rows
from tests.support.training_rows import TINY

from app.core.contracts import canonical_json, sha256_ref
from app.core.enums import Mode
from app.learning.colab_import import ImportRefused, trusted_card
from app.learning.colab_job import JobSpec
from app.learning.trainer import TrainedModel, adapter_hash, train
from app.prediction.adapters import lightgbm_native

D_REF = training_rows.DATASET_REF
REFS = [f"dataset:{D_REF}"]
COMMIT = "a" * 40


@functools.cache
def _model() -> TrainedModel:
    return train(training_rows.rows(), TINY, dataset_ref=D_REF, code_commit=COMMIT)


def _job(**change: Any) -> JobSpec:
    config = {k: v for k, v in TINY.as_json.items() if k != "seeds"}
    fields: dict[str, Any] = {
        "job_id": "j1", "protocol_hash": "sha256:" + "0" * 64, "config": config,
        "dataset_path": "dataset.jsonl", "dataset_hash": "sha256:" + "1" * 64,
        "code_sha": COMMIT, "seeds": TINY.seeds, "model_id": "m04-lgbm", "model_version": "1",
        "fold": 0,
    }  # fmt: skip
    fields.update(change)
    return JobSpec(**fields)


def _card(weights: bytes, job: JobSpec | None = None, **kw: Any) -> Any:
    args: dict[str, Any] = {"job": job or _job(), "dataset_ref": D_REF, "evidence_refs": REFS}
    args.update(kw)
    return trusted_card(weights, training_rows.rows(), **args)


def _edited(change: dict[str, Any]) -> bytes:
    w = json.loads(_model().weights)
    w.update(change)
    return canonical_json(w)


def test_the_rebuilt_card_is_the_trainers_own_card_limited_to_shadow() -> None:
    model = _model()
    expected = model.card(model_id="m04-lgbm", model_version="1", evidence_refs=REFS)
    card = _card(model.weights)
    assert card == expected.model_copy(update={"supported_modes": [Mode.SHADOW]})
    assert card.artifact_hash == adapter_hash() and card.calibrated
    assert card.weights_hash == sha256_ref(model.weights)
    lightgbm_native.build(card, model.weights)  # the adapter accepts the pair


def test_the_dataset_commit_and_fold_are_the_jobs() -> None:
    weights = _model().weights
    with pytest.raises(ImportRefused, match="dataset"):
        _card(weights, dataset_ref="other@1")
    with pytest.raises(ImportRefused, match="commit"):
        _card(weights, _job(code_sha="b" * 40))
    with pytest.raises(ImportRefused, match="fold"):
        _card(weights, _job(fold=1))


def test_the_config_and_seeds_are_the_jobs_not_only_self_consistent() -> None:
    """A VM may not train another config than the job pinned, even a self-consistent one."""
    weights = _model().weights
    with pytest.raises(ImportRefused, match="job's config"):
        _card(weights, _job(config={**_job().config, "num_leaves": 9}))
    with pytest.raises(ImportRefused, match="job's config"):
        _card(weights, _job(seeds=[1, 2]))


def test_a_cutoff_earlier_than_the_labels_read_is_refused() -> None:
    """A VM that understates the cutoff would let `predict` score rows it trained on."""
    w = json.loads(_model().weights)
    early = datetime.fromisoformat(w["training_cutoff"]) - timedelta(days=1)
    with pytest.raises(ImportRefused, match="latest label read"):
        _card(_edited({"training_cutoff": early.isoformat()}))


def test_a_temperature_the_calibration_slice_does_not_give_is_refused() -> None:
    w = json.loads(_model().weights)
    with pytest.raises(ImportRefused, match="calibration slice"):
        _card(_edited({"temperature": repr(float(w["temperature"]) * 1.5)}))
    with pytest.raises(ImportRefused, match="temperature"):
        _card(_edited({"temperature": True}))


def test_a_temperature_off_by_float_noise_is_accepted() -> None:
    """The VM's BLAS or CPU may land the golden-section search a hair away; the loss at
    that temperature is the same to well within LOSS_EPSILON."""
    w = json.loads(_model().weights)
    noisy = _edited({"temperature": repr(float(w["temperature"]) * (1 + 1e-7))})
    assert _card(noisy).weights_hash == sha256_ref(noisy)


def test_a_config_that_is_not_the_one_its_hash_names_is_refused() -> None:
    w = json.loads(_model().weights)
    with pytest.raises(ImportRefused, match="hash names"):
        _card(_edited({"config": {**w["config"], "num_leaves": 9}}))


def test_a_booster_that_is_not_the_one_its_hash_names_is_refused() -> None:
    w = json.loads(_model().weights)
    b = [dict(x) for x in w["boosters"]]
    b[0]["model"] = b[0]["model"].replace("tree\n", "tree\n\n", 1)
    with pytest.raises(ImportRefused, match="booster seed 1 is not the one its hash names"):
        _card(_edited({"boosters": b}))


def test_a_booster_of_another_shape_is_refused_before_it_scores() -> None:
    """Checked right after parsing: a booster over other features never predicts here."""
    other = train(training_rows.rows(), training_rows.CROSS_TINY.model_copy(
        update={"features": training_rows.FEATURES[:1]}), dataset_ref=D_REF,
        code_commit=COMMIT)  # fmt: skip
    b = [dict(x) for x in json.loads(_model().weights)["boosters"]]
    alien = json.loads(other.weights)["boosters"][0]["model"]
    b[0] = {**b[0], "model": alien, "sha256": sha256_ref(alien.encode())}
    with pytest.raises(ImportRefused, match="does not score 3 classes"):
        _card(_edited({"boosters": b}))


def test_malformed_weights_are_refused_as_imports() -> None:
    with pytest.raises(ImportRefused, match="not JSON"):
        _card(b"\x80\x04not json")
    with pytest.raises(ImportRefused, match="booster"):
        _card(_edited({"boosters": ["x", "y", "z"]}))
    with pytest.raises(ImportRefused, match="booster seed 1 does not parse"):
        w = json.loads(_model().weights)
        bad = [{**w["boosters"][0], "model": "garbage", "sha256": sha256_ref(b"garbage")},
               *w["boosters"][1:]]  # fmt: skip
        _card(_edited({"boosters": bad}))


def test_seeds_must_be_the_configs() -> None:
    w = json.loads(_model().weights)
    with pytest.raises(ImportRefused, match="seed"):
        _card(_edited({"boosters": w["boosters"][:2]}))


def test_the_leak_checks_run_as_in_training() -> None:
    """`train` refuses a feature that predicts the label almost perfectly; so does this."""
    rows = training_rows.rows()
    leaky = [{**r, "features": {**r["features"], training_rows.FEATURES[1]: {
        "UP": "1", "DOWN": "-1", "FLAT": "0"}[r["barrier_labels"]["H1x1"]["outcome"]]}}
        for r in rows]  # fmt: skip
    with pytest.raises(ImportRefused, match="leak"):
        trusted_card(_model().weights, leaky, job=_job(), dataset_ref=D_REF, evidence_refs=REFS)


def test_weights_whose_header_disagrees_with_the_config_are_refused_before_scoring() -> None:
    for change, words in (
        ({"classes": ["UP", "FLAT", "DOWN"]}, "class order"),
        ({"features": list(reversed(TINY.features))}, "features"),
        ({"label_version": "tb.v0"}, "label version"),
        ({"feature_schema": "m04.transforms.v2"}, "feature schema"),
    ):
        with pytest.raises(ImportRefused, match=f"header: {words}"):
            _card(_edited(change))


def test_malformed_headers_and_records_are_refused() -> None:
    with pytest.raises(ImportRefused, match=r"not m04.lightgbm.v1"):
        _card(_edited({"format": "other"}))
    with pytest.raises(ImportRefused, match=r"not m04.lightgbm.v1"):
        _card(b"[1, 2]")
    with pytest.raises(ImportRefused, match="training record"):
        _card(_edited({"training": {"fold": -1}}))
    with pytest.raises(ImportRefused, match="carries seeds"):
        _card(_model().weights, _job(config={**_job().config, "seeds": [1, 2, 3]}))


def test_a_fold_with_no_rows_or_rows_of_another_schema_is_refused() -> None:
    weights = _model().weights
    rows = training_rows.rows()
    no_cal = [r for r in rows if training_rows.part(r) != "validation"]
    with pytest.raises(ImportRefused, match="no labelled train or validation rows"):
        trusted_card(weights, no_cal, job=_job(), dataset_ref=D_REF, evidence_refs=REFS)
    other = [{**r, "feature_schema": "m02.features.v2"} for r in rows]
    with pytest.raises(ImportRefused, match="do not read as the job's config"):
        trusted_card(weights, other, job=_job(), dataset_ref=D_REF, evidence_refs=REFS)


def test_the_fold_is_non_negative_and_bound_into_the_returned_manifest() -> None:
    from pydantic import ValidationError

    from app.learning import colab_vm

    with pytest.raises(ValidationError):
        _job(fold=-1)
    assert colab_vm.binding(_job(fold=2).model_dump(mode="json"))["fold"] == 2


def test_hostile_temperatures_and_texts_are_refused_as_imports() -> None:
    for t in ("0", "-1", "NaN", "sNaN", "Infinity"):
        with pytest.raises(ImportRefused, match="temperature"):
            _card(_edited({"temperature": t}))
    w = json.loads(_model().weights)
    lone = [{**w["boosters"][0], "model": "tree\ud800"}, *w["boosters"][1:]]
    with pytest.raises(ImportRefused, match="booster seed 1 is not the one its hash names"):
        _card(_edited({"boosters": lone}))


def test_the_training_records_seeds_must_be_the_configs() -> None:
    w = json.loads(_model().weights)
    with pytest.raises(ImportRefused, match="job's config"):
        _card(_edited({"training": {**w["training"], "seeds": [3, 2, 1]}}))


def test_too_few_rows_to_split_is_named_as_such() -> None:
    rows = training_rows.rows()
    train_rows = [r for r in rows if training_rows.part(r) == "train"][:1]
    cal = [r for r in rows if training_rows.part(r) == "validation"]
    with pytest.raises(ImportRefused, match="cannot split"):
        trusted_card(_model().weights, train_rows + cal, job=_job(), dataset_ref=D_REF,
                     evidence_refs=REFS)  # fmt: skip


def _swap_booster(index: int, text: str) -> bytes:
    w = json.loads(_model().weights)
    b = [dict(x) for x in w["boosters"]]
    b[index] = {**b[index], "model": text, "sha256": sha256_ref(text.encode())}
    return _edited({"boosters": b})


def test_a_booster_whose_own_parameters_are_not_the_jobs_is_refused() -> None:
    """The booster text records the parameters it was trained with; a VM declaring the
    job's config over a booster trained otherwise is refused on that record."""
    text = json.loads(_model().weights)["boosters"][0]["model"]
    assert "[num_leaves: 4]" in text
    with pytest.raises(ImportRefused, match="parameters"):
        _card(_swap_booster(0, text.replace("[num_leaves: 4]", "[num_leaves: 9]")))


def test_a_booster_whose_trees_exceed_the_configs_leaves_is_refused() -> None:
    """Even with its parameter record rewritten, a tree bigger than the job's
    `num_leaves` shows it was not trained under the job's config."""
    bigger = train(training_rows.rows(), TINY.model_copy(update={"num_leaves": 12,
                   "max_depth": 6}), dataset_ref=D_REF, code_commit=COMMIT)  # fmt: skip
    text = json.loads(bigger.weights)["boosters"][0]["model"]
    forged = text.replace("[num_leaves: 12]", "[num_leaves: 4]").replace(
        "[max_depth: 6]", "[max_depth: 3]")  # fmt: skip
    with pytest.raises(ImportRefused, match="leaves"):
        _card(_swap_booster(0, forged))


def test_config_and_temperature_strings_that_do_not_parse_are_refused() -> None:
    with pytest.raises(ImportRefused, match="not a LightGBMConfig"):
        _card(_model().weights, _job(config={"bogus": 1}))
    with pytest.raises(ImportRefused, match="temperature"):
        _card(_edited({"temperature": "abc"}))


def test_a_temperature_outside_the_trainers_search_range_is_refused() -> None:
    """A tiny T overflows `calibrate` to NaN, and NaN compares False: the check must fail
    closed, not pass a NaN loss (OpenCode on #241)."""
    for t in ("1e-320", "0.01", "25"):
        with pytest.raises(ImportRefused, match="search range"):
            _card(_edited({"temperature": t}))


def test_a_booster_with_more_rounds_than_the_config_is_refused() -> None:
    """A job of 20 rounds; one booster spliced in from a 200-round run, its parameter
    record rewritten to claim 20."""
    short = TINY.model_copy(update={"num_boost_round": 20})
    base = train(training_rows.rows(), short, dataset_ref=D_REF, code_commit=COMMIT)
    text = json.loads(_model().weights)["boosters"][0]["model"]
    assert text.count("Tree=") > 20 * 3
    forged = text.replace("[num_iterations: 200]", "[num_iterations: 20]")
    w = json.loads(base.weights)
    b = [dict(x) for x in w["boosters"]]
    b[0] = {**b[0], "model": forged, "sha256": sha256_ref(forged.encode())}
    job = _job(config={**_job().config, "num_boost_round": 20})
    with pytest.raises(ImportRefused, match="more trees"):
        _card(canonical_json({**w, "boosters": b}), job)


def test_an_empty_booster_text_is_refused_as_an_import() -> None:
    """OpenCode round 5 on #241 expected a plain ValueError; lightgbm 4.7 raises
    LightGBMError, so this pins that it stays an ImportRefused."""
    w = json.loads(_model().weights)
    b = [{**w["boosters"][0], "model": "", "sha256": sha256_ref(b"")}, *w["boosters"][1:]]
    with pytest.raises(ImportRefused, match="booster seed 1 does not parse"):
        _card(_edited({"boosters": b}))

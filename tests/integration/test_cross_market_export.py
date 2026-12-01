"""Export with cross-market versions (#217; PRD #214 slice 3). Each row's features are the
v1 transforms plus the six cross features, read point in time at the snapshot's
`available_at` from each cross symbol's own version, on the schedule its source is bound
to. A cross version must be a data-only source of that symbol; anything else is refused."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.integration.test_label_transform_parity import (
    H4,
    M15,
    PLAN,
    T0,
    N,
    Stationary,
    _bar_close,
    _gold,
    _record,
)
from tests.support.cross_market import cross_bars

from app.core.enums import Mode
from app.learning.export import export_dataset
from app.market_data.sources import Sealed, SourceRegistry, UnknownSource
from app.market_data.store import CandleStore
from app.prediction.cross_market import (
    CROSS_FEATURE_SET,
    CROSS_SCHEMA,
    CROSS_SYMBOLS,
    cross_from_store,
    cross_keys,
)
from app.prediction.engine import load_baseline
from app.prediction.transforms import TRANSFORM_SCHEMA, transform_keys

KEYS = {"XAGUSD": "dukascopy-xagusd", "EURUSD": "dukascopy-eurusd"}
CROSS = {"XAGUSD": "xag-t", "EURUSD": "eur-t"}


def _cross(conn: sqlite3.Connection, versions: dict[str, str] = CROSS,
           keys: dict[str, str] = KEYS, eur_until: datetime | None = None,
           ) -> dict[str, CandleStore]:  # fmt: skip
    """Cross bars for the whole gold range, each symbol bound to its data-only key."""
    bars = cross_bars(_bar_close(N) + timedelta(hours=1), start=T0 - timedelta(days=2))
    stores = {}
    for sym, version in versions.items():
        SourceRegistry(conn).register(version, keys[sym])
        stores[sym] = CandleStore(conn, dataset_version=version)
        for series in bars[sym].values():
            for bar in series:
                if sym != "EURUSD" or eur_until is None or bar.close_time <= eur_until:
                    stores[sym].save(bar)
    return stores


def _export(conn: sqlite3.Connection, out: Path, **kw: object) -> tuple[list[dict], object]:  # type: ignore[type-arg]
    manifest = export_dataset(
        conn, symbol="XAUUSD", timeframe=M15, horizons=[H4], dataset_versions=["v1"],
        window_start=_bar_close(0), window_end=_bar_close(N), dataset_id="xau-x",
        version=out.stem, out=out, transforms=True, session=None, **PLAN, **kw,  # type: ignore[arg-type]
    )  # fmt: skip
    return [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()], manifest


@pytest.fixture
def gold(conn: sqlite3.Connection) -> CandleStore:
    store = _gold(conn, "v1")
    _record(conn, store, load_baseline(Stationary(), mode=Mode.DEMO))
    return store


def test_rows_carry_the_v1_transforms_plus_the_cross_features_read_at_available_at(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path
) -> None:
    stores = _cross(conn)
    rows, manifest = _export(conn, tmp_path / "x.jsonl", cross_versions=CROSS)
    plain, plain_manifest = _export(conn, tmp_path / "p.jsonl")
    refs0 = plain_manifest.source_refs  # type: ignore[attr-defined]
    assert f"transforms:{TRANSFORM_SCHEMA}" in refs0 and not any(
        r.startswith("cross:") for r in refs0
    )
    assert rows and {r["feature_schema"] for r in rows} == {CROSS_SCHEMA}
    assert CROSS_SCHEMA != TRANSFORM_SCHEMA
    v1 = {r["as_of"]: r["features"] for r in plain}
    schedules = {s: SourceRegistry(conn).resolve_schedule(v, None) for s, v in CROSS.items()}
    for r in rows:
        assert set(r["features"]) == set(transform_keys([M15])) | set(cross_keys())
        assert {k: r["features"][k] for k in v1[r["as_of"]]} == v1[r["as_of"]]  # v1 unchanged
        at = datetime.fromisoformat(r["available_at"])
        want = cross_from_store(at, stores, schedules)
        assert {k: r["features"][k] for k in cross_keys()} == {
            k: None if v is None else str(v) for k, v in want.items()}  # fmt: skip
    assert any(r["features"]["X.EURUSD.M15.log_return"] is not None for r in rows)
    assert {manifest.data_sources[v] for v in CROSS.values()} == set(KEYS.values())  # type: ignore[attr-defined]
    refs = manifest.source_refs  # type: ignore[attr-defined]
    assert f"transforms:{CROSS_SCHEMA}" in refs and f"cross:{CROSS_FEATURE_SET}" in refs
    assert {f"cross:{s}:{v}" for s, v in CROSS.items()} <= set(refs)


def test_cross_versions_need_the_transforms(conn: sqlite3.Connection, gold: CandleStore,
                                            tmp_path: Path) -> None:  # fmt: skip
    _cross(conn)
    with pytest.raises(ValueError, match="transforms"):
        export_dataset(
            conn, symbol="XAUUSD", timeframe=M15, horizons=[H4], dataset_versions=["v1"],
            window_start=_bar_close(0), window_end=_bar_close(N), dataset_id="xau-x",
            version="1", out=tmp_path / "x.jsonl", transforms=False, session=None,
            cross_versions=CROSS, **PLAN,  # type: ignore[arg-type]
        )  # fmt: skip


@pytest.mark.parametrize(
    ("versions", "keys", "match"),
    [({"XAGUSD": "xag-t"}, KEYS, "every cross symbol"),  # EURUSD missing
     (CROSS, {"XAGUSD": "dukascopy-eurusd", "EURUSD": "dukascopy-eurusd"},
      "a EURUSD source"),  # silver bound to a EURUSD key
     (CROSS, {"XAGUSD": "dukascopy", "EURUSD": "dukascopy-eurusd"}, "data-only")],  # tradable key
)  # fmt: skip
def test_a_cross_version_must_be_a_data_only_source_of_its_symbol(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path,
    versions: dict[str, str], keys: dict[str, str], match: str,
) -> None:  # fmt: skip
    _cross(conn, versions, keys)
    with pytest.raises(ValueError, match=match):
        _export(conn, tmp_path / "x.jsonl", cross_versions=versions)
    assert not (tmp_path / "x.jsonl").exists()


def test_an_unbound_cross_version_is_refused(conn: sqlite3.Connection, gold: CandleStore,
                                             tmp_path: Path) -> None:  # fmt: skip
    with pytest.raises(UnknownSource):
        _export(conn, tmp_path / "x.jsonl", cross_versions=CROSS)


def test_cross_symbols_are_the_pre_declared_two() -> None:
    assert set(CROSS) == set(CROSS_SYMBOLS)


def test_the_coverage_script_counts_kept_and_dropped_rows_per_window(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path
) -> None:
    import runpy

    _cross(conn)
    rows, _ = _export(conn, tmp_path / "x.jsonl", cross_versions=CROSS)
    script = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "cross_coverage.py"))
    got = script["coverage"](rows)
    for w, c in got.items():
        in_w = [r for r in rows if (w == "holdout" and r["split"] == "holdout") or (
            w != "holdout" and int(w.split(":")[1]) in r["folds"][w.split(":")[0]])]  # fmt: skip
        assert c["rows"] == len(in_w)
        assert c["kept"] == sum(all(r["features"][k] is not None for k in cross_keys())
                                for r in in_w)  # fmt: skip
    assert list(got)[:2] == ["train:0", "test:0"] and list(got)[-1] == "holdout"
    r0 = next(r for r in rows if r["split"] == "development"
              and all(r["features"][k] is not None for k in cross_keys()))  # fmt: skip
    has = [f"{part}:{k}" for part in ("train", "test") for k in r0["folds"][part]]
    assert has
    r0["features"]["X.XAGUSD.H1.log_return"] = None
    after = script["coverage"](rows)
    for w in has:  # every window holding that row counts it once as missing XAGUSD
        assert after[w]["none:XAGUSD"] == got[w].get("none:XAGUSD", 0) + 1
        assert after[w]["kept"] == got[w]["kept"] - 1
        for k in cross_keys():  # and once under that one key, no other (#217 fold 20)
            bump = 1 if k == "X.XAGUSD.H1.log_return" else 0
            assert after[w].get(f"none:{k}", 0) == got[w].get(f"none:{k}", 0) + bump


def test_a_window_reaching_into_the_seal_is_refused_for_a_sealed_cross_source(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path
) -> None:
    """The gold version here is unsealed (`dukascopy`); the cross sources are sealed from
    2023-11-28, so a window from before the holdout's end to now is refused for them."""
    _cross(conn)
    with pytest.raises(Sealed, match=r"dukascopy-(eurusd|xagusd)"):
        export_dataset(
            conn, symbol="XAUUSD", timeframe=M15, horizons=[H4], dataset_versions=["v1"],
            window_start=datetime(2023, 1, 2, tzinfo=UTC), window_end=_bar_close(N),
            dataset_id="xau-sealed", version="x", out=tmp_path / "x.jsonl", transforms=True,
            session=None, cross_versions=CROSS, **PLAN,  # type: ignore[arg-type]
        )  # fmt: skip
    assert not (tmp_path / "x.jsonl").exists()


def test_the_coverage_script_prints_each_windows_dropped_share(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    import runpy

    _cross(conn)
    rows, manifest = _export(conn, tmp_path / "x.jsonl", cross_versions=CROSS)
    assert {"session:xauusd-ny-1700", "session:fx-ny-1700"} <= set(manifest.source_refs)  # type: ignore[attr-defined]
    path = str(Path(__file__).parents[2] / "scripts" / "cross_coverage.py")
    script = runpy.run_path(path)
    assert script["dropped_percent"]({"rows": 8, "kept": 6}) == 25.0
    assert script["dropped_percent"]({"rows": 0, "kept": 0}) == 0.0
    folds = len(manifest.folds)  # type: ignore[attr-defined]
    monkeypatch.setattr("sys.argv", ["cross_coverage.py", str(tmp_path / "x.jsonl"), str(folds)])
    runpy.run_path(path, run_name="__main__")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("window rows kept dropped%")
    for line, (w, c) in zip(lines[1:], script["coverage"](rows, folds).items(), strict=True):
        assert line.split() == [w, str(c["rows"]), str(c["kept"]),
                                f"{script['dropped_percent'](c):.2f}",
                                *(str(c.get(f"none:{s}", 0)) for s in CROSS_SYMBOLS),
                                *(str(c.get(f"none:{k}", 0)) for k in cross_keys())]  # fmt: skip
    assert lines[0].split()[-len(cross_keys()) :] == [f"none:{k}" for k in cross_keys()]


def test_a_sparse_cross_store_exports_nulls_that_coverage_counts(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path
) -> None:
    """EURUSD stops quoting halfway: the real export writes null EURUSD features from then
    on, XAGUSD's stay, and coverage counts the dropped rows; a zero-row fold still lists."""
    import runpy

    cut = _bar_close(N // 2)
    stores = _cross(conn, eur_until=cut)
    assert stores["EURUSD"].bars("EURUSD", M15, as_of=_bar_close(N))[-1].close_time <= cut
    rows, manifest = _export(conn, tmp_path / "s.jsonl", cross_versions=CROSS)
    late = [
        r for r in rows if datetime.fromisoformat(r["available_at"]) > cut + timedelta(minutes=31)
    ]
    assert late and all(r["features"]["X.EURUSD.M15.log_return"] is None for r in late)
    assert all(r["features"]["X.XAGUSD.M15.log_return"] is not None for r in late)
    script = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "cross_coverage.py"))
    got = script["coverage"](rows, len(manifest.folds))  # type: ignore[attr-defined]
    assert sum(c.get("none:EURUSD", 0) for c in got.values()) >= len(late)
    for w, c in got.items():  # exact totals: per key, and per symbol counted once per row
        in_w = [r for r in rows if (w == "holdout" and r["split"] == "holdout") or (
            w != "holdout" and int(w.split(":")[1]) in r["folds"][w.split(":")[0]])]  # fmt: skip
        for k in cross_keys():
            assert c.get(f"none:{k}", 0) == sum(r["features"][k] is None for r in in_w)
        for s in CROSS_SYMBOLS:
            assert c.get(f"none:{s}", 0) == sum(
                any(r["features"][k] is None for k in cross_keys() if f".{s}." in k)
                for r in in_w)  # fmt: skip
    assert any(c.get("none:X.EURUSD.M15.log_return", 0) > 1 for c in got.values())
    assert len([w for w in got if w != "holdout"]) == 2 * len(manifest.folds)  # type: ignore[attr-defined]
    assert script["coverage"]([], 2) == {"train:0": {"rows": 0, "kept": 0},
                                         "test:0": {"rows": 0, "kept": 0},
                                         "train:1": {"rows": 0, "kept": 0},
                                         "test:1": {"rows": 0, "kept": 0},
                                         "holdout": {"rows": 0, "kept": 0}}  # fmt: skip


def test_a_version_given_as_both_gold_and_cross_is_refused(
    conn: sqlite3.Connection, gold: CandleStore, tmp_path: Path
) -> None:
    _cross(conn)
    with pytest.raises(ValueError, match="both gold and cross"):
        export_dataset(
            conn, symbol="XAUUSD", timeframe=M15, horizons=[H4],
            dataset_versions=["v1", "xag-t"], window_start=_bar_close(0),
            window_end=_bar_close(N), dataset_id="xau-dup", version="1",
            out=tmp_path / "x.jsonl", transforms=True, session=None,
            cross_versions=CROSS, **PLAN,  # type: ignore[arg-type]
        )  # fmt: skip


def test_the_coverage_cli_requires_the_fold_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runpy

    (tmp_path / "x.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["cross_coverage.py", str(tmp_path / "x.jsonl")])
    with pytest.raises(SystemExit):
        runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "cross_coverage.py"),
                       run_name="__main__")  # fmt: skip

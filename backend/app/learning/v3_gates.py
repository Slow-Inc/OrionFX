"""Protocol v3's decision rules as code (the v3 protocol draft,
`docs/research/2026-11-30-m04-protocol-v3-draft.md` §4, PR #227: outcomes 1 and 2). Fixed
before the pin, so the outcome comes from these functions applied to
`scripts/walkforward.py evaluate`'s result JSONs, never from a reading of them.

`check_counted(result, rows_sha256=)` refuses (`ValueError`) a result that is not a counted
v3 run: not on `rows_sha256` (bare hex), not run with `v2_gates.RUN_SETTINGS`, or not
bootstrapped with `RUN_SEED`.

`stops(x1, rows_sha256=)` is outcome 1: `v2_gates.no_edge` on a checked X1 result
(`no_edge` itself checks neither run settings nor rows).

`wins(candidate, comparator, twins, comparator_hash=, rows_sha256=)` is outcome 2:
- **Refuses** (`ValueError`) inputs that are not the pre-registered comparison:
  - a candidate whose features are not the comparator's followed by `cross_keys()`, in
    that order, or that differs from the comparator in any other setting, seeds included;
  - a comparator whose seed-free hash is not `comparator_hash` or whose seeds are not
    `B0S_SEEDS` (so a twin cannot stand in for B0s);
  - a twin off B0s's config or off its pinned seed set (`AA_SEEDS`), or not exactly three;
  - an input that fails `check_counted`;
  - an input with at least `MIN_TRADES` trades and no finite expectancy, or a candidate
    whose direction-skill LB is not a finite number.
- **Floor branch** (B0s has at least `MIN_TRADES` trades): X1's proxy expectancy must beat
  B0s's through `compare_to_floor` at f = max(`aa_noise_floor` of the seed sets among B0s
  and the twins with at least `MIN_TRADES` trades, `MIN_FLOOR`); with fewer than two such
  sets, f = `MIN_FLOOR`. A thin twin leaves the floor; it never lets X1 skip the comparison.
- **Fallback branch** (B0s below `MIN_TRADES`, as v2 section 5): X1's zero-filled daily
  P&L mean LB > 0.
- In both branches X1 needs at least `MIN_TRADES` trades and a direction-skill LB > 0 (G1b).

`comparator_hash` is `config_hash` of `LightGBMConfig.model_validate(b0s.json).as_json`
without `seeds`: the form a result's `config` carries (the raw file omits defaults).
"""

import math
import re
from collections.abc import Sequence
from typing import Any

from app.learning.v2_gates import MIN_TRADES, RUN_SETTINGS, no_edge
from app.prediction.adapters.lightgbm_native import config_hash
from app.prediction.cross_market import cross_keys
from app.validation.claimstats import Comparison, aa_noise_floor, compare_to_floor

B0S_SEEDS = [1, 2, 3, 4, 5]
"""B0s's and X1's pinned seeds (v2's B0)."""
AA_SEEDS = ([6, 7, 8, 9, 10], [11, 12, 13, 14, 15], [16, 17, 18, 19, 20])
"""The pinned seed sets of the three A/A twins, in order (aa, aa2, aa3)."""
AA_NAMES = ("aa", "aa2", "aa3")
RUN_SEED = 132
"""The bootstrap seed every input must use (v2's runs), so no input is re-drawn."""
_HEX64 = re.compile(r"[0-9a-f]{64}")
MIN_FLOOR = 0.020
"""The floor's minimum in $/trade: v2's measured A/A gap, so v3's bar is never lower."""


def _without(config: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in config.items() if k not in keys}


def seed_free_hash(result: dict[str, Any]) -> str:
    """The config identity the run log counts: the result's `config` without `seeds`."""
    return config_hash(_without(result["config"], "seeds"))


def _trades(result: dict[str, Any]) -> int:
    return int(result["ev_proxy"]["trades"])


def _finite(value: Any, what: str) -> float:
    if not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{what} is not a finite number")
    return float(value)


def _expectancy(result: dict[str, Any]) -> float:
    return _finite(result["ev_proxy"].get("expectancy"), "an input's expectancy")


def check_counted(result: dict[str, Any], *, rows_sha256: str) -> None:
    """Refuse a result that is not a counted v3 run on the counted subset's rows."""
    if not _HEX64.fullmatch(rows_sha256):
        raise ValueError("rows_sha256 must be bare lowercase hex (the result's rows_sha256)")
    if result["rows_sha256"] != rows_sha256:
        raise ValueError("an input is not on the counted subset's rows")
    run = result.get("run") or {}
    if any(run.get(k) != v for k, v in RUN_SETTINGS.items()) or run.get("seed") != RUN_SEED:
        raise ValueError("an input was not run with the protocol's settings and seed")


def stops(x1: dict[str, Any], *, rows_sha256: str) -> bool:
    """Outcome 1: X1 has no edge (`v2_gates.no_edge`), judged only on a counted result."""
    check_counted(x1, rows_sha256=rows_sha256)
    return no_edge(x1)


def _check(candidate: dict[str, Any], comparator: dict[str, Any],
           twins: Sequence[dict[str, Any]], comparator_hash: str, rows_sha256: str
           ) -> None:  # fmt: skip
    if len(twins) != len(AA_SEEDS):  # zip(strict=True) would raise too, less clearly
        raise ValueError(f"need exactly {len(AA_SEEDS)} A/A twins, got {len(twins)}")
    comp, cand = comparator["config"], candidate["config"]
    if seed_free_hash(comparator) != comparator_hash or list(comp["seeds"]) != B0S_SEEDS:
        raise ValueError("the comparator is not the pinned B0s config on its seeds")
    if list(cand["features"]) != [*comp["features"], *cross_keys()]:
        raise ValueError("the candidate's features are not B0s's followed by the cross keys")
    if _without(cand, "features") != _without(comp, "features"):
        raise ValueError("the candidate differs from B0s in more than its features")
    for twin, seeds in zip(twins, AA_SEEDS, strict=True):
        if seed_free_hash(twin) != comparator_hash or list(twin["config"]["seeds"]) != seeds:
            raise ValueError(f"an A/A twin is not B0s's config on its pinned seeds {seeds}")
    for r in (candidate, comparator, *twins):
        check_counted(r, rows_sha256=rows_sha256)
        if _trades(r) >= MIN_TRADES:
            _expectancy(r)


def wins(candidate: dict[str, Any], comparator: dict[str, Any],
         twins: Sequence[dict[str, Any]], *, comparator_hash: str, rows_sha256: str
         ) -> dict[str, Any]:  # fmt: skip
    """Whether X1 (`candidate`) wins against B0s (`comparator`), with the branch, the floor
    and the numbers posted on #132. Raises on inputs outside the pre-registered comparison."""
    _check(candidate, comparator, twins, comparator_hash, rows_sha256)
    x1_trades, b0s_trades = _trades(candidate), _trades(comparator)
    enough = x1_trades >= MIN_TRADES
    direction = _finite(candidate["direction_skill"]["lower"], "X1's direction-skill LB")
    out: dict[str, Any] = {"x1_trades": x1_trades, "b0s_trades": b0s_trades,
                           "direction_lower": direction}  # fmt: skip
    if b0s_trades >= MIN_TRADES:
        named = zip(("b0s", *AA_NAMES), (comparator, *twins), strict=True)
        values = {n: _expectancy(r) for n, r in named if _trades(r) >= MIN_TRADES}
        floor = MIN_FLOOR
        if len(values) >= 2:
            floor = max(aa_noise_floor(list(values.values())), MIN_FLOOR)
        x1 = _expectancy(candidate) if enough else None
        b0s = values["b0s"]
        economic = x1 is not None and compare_to_floor(
            x1, b0s, floor=floor, higher_is_better=True) is Comparison.BETTER  # fmt: skip
        out |= {"branch": "floor", "floor": floor, "floor_sets": len(values),
                "floor_values": values, "x1_expectancy": x1, "b0s_expectancy": b0s}  # fmt: skip
    else:
        lower = _finite(candidate["ev_proxy"]["daily_pnl_mean"]["lower"], "X1's daily P&L LB")
        out |= {"branch": "fallback", "floor": None, "daily_pnl_mean_lower": lower}
        economic = lower > 0
    out["wins"] = bool(enough and direction > 0 and economic)
    return out

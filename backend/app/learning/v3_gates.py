"""Protocol v3's decision rules as code (the v3 protocol draft,
`docs/research/2026-11-30-m04-protocol-v3-draft.md` §4, PR #227: outcomes 1 and 2). Fixed
before the pin, so the outcome comes from these functions applied to
`scripts/walkforward.py evaluate`'s result JSONs, never from a reading of them.

`check_counted(result, rows_sha256=)` refuses (`ValueError`) a result that is not a counted
v3 run: not on `rows_sha256` (bare hex), not run with `v2_gates.RUN_SETTINGS`, not
bootstrapped with `RUN_SEED`, or not run on `LIGHTGBM_VERSION`.

`stops(candidate, comparator, comparator_hash=, rows_sha256=)` is outcome 1:
`v2_gates.no_edge` on X1, after the same identity checks `wins` makes on X1 and B0s, and
`check_counted` on both. `no_edge` itself checks neither run settings, rows nor config, and
reads a NaN expectancy as "has money", so `stops` also refuses a non-finite expectancy.

Both functions raise `ValueError` for a malformed result: a missing or mistyped field that
a rule reads (a thin input's expectancy is not read, so it is not checked). A caller has
one refusal to handle; a call with the wrong arguments stays a `TypeError`. The catch is
broad on purpose: any `KeyError`, `TypeError` or `AttributeError` inside fails closed as a
refusal, never as a verdict. `stops` needs B0s's result too, to check X1's identity, so a
malformed B0s refuses outcome 1. A NaN direction-skill LB is weak in both outcomes (v2's
`no_edge` reading): such an X1 stops if it also has no economic edge, and otherwise neither
stops nor wins (outcome 3).

`wins(candidate, comparator, twins, comparator_hash=, rows_sha256=)` is outcome 2:
- **Refuses** (`ValueError`) inputs that are not the pre-registered comparison:
  - a candidate whose features are not the comparator's followed by `cross_keys()`, in
    that order, or that differs from the comparator in any other setting, seeds included;
  - a comparator whose seed-free hash is not `comparator_hash` or whose seeds are not
    `B0S_SEEDS` (so a twin cannot stand in for B0s);
  - a twin off B0s's config or off its pinned seed set (`AA_SEEDS`), or not exactly three;
  - an input that fails `check_counted`;
  - an input with at least `MIN_TRADES` trades and no finite expectancy, or a candidate
    whose direction-skill LB is infinite or not a number (NaN is read as weak, above).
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

import inspect
import math
import re
from collections.abc import Callable, Sequence
from functools import wraps
from typing import Any

from app.learning.v2_gates import MIN_TRADES, RUN_SETTINGS, no_edge
from app.prediction.adapters.lightgbm_native import config_hash
from app.prediction.cross_market import cross_keys
from app.validation.claimstats import Comparison, aa_noise_floor, compare_to_floor

B0S_SEEDS = (1, 2, 3, 4, 5)
"""B0s's and X1's pinned seeds (v2's B0)."""
TWINS = {"aa": (6, 7, 8, 9, 10), "aa2": (11, 12, 13, 14, 15), "aa3": (16, 17, 18, 19, 20)}
"""The three A/A twins' names and pinned seed sets, in order."""
AA_SEEDS = tuple(TWINS.values())
AA_NAMES = tuple(TWINS)
LIGHTGBM_VERSION = "4.7.0"
"""The LightGBM every input must record in `run.lightgbm`: the version `uv.lock` pins. The
result JSON records only LightGBM's version, so it is the dependency checked here; numpy and
the rest of the numeric stack are fixed by `uv.lock` and the run's clean worktree, not by
this check."""
RUN_SEED = 132
"""The bootstrap seed every input must use (v2's runs), so no input is re-drawn."""
_HEX64 = re.compile(r"[0-9a-f]{64}")
MIN_FLOOR = 0.020
"""The floor's minimum in $/trade: v2's bar, its raw B0 - A/A expectancy gap (0.0201, v1's
floor definition), rounded to 0.020 as the v3 draft pins it. It is a raw gap, not a band
of `aa_noise_floor`'s kind: that formula on v2's B0/A/A pair gives about 0.039."""


def _without(config: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in config.items() if k not in keys}


def seed_free_hash(result: dict[str, Any]) -> str:
    """The config identity the run log counts: the result's `config` without `seeds`."""
    return config_hash(_without(result["config"], "seeds"))


def _trades(result: dict[str, Any]) -> int:
    t = result["ev_proxy"]["trades"]
    if type(t) is not int:
        raise ValueError(f"trades is not an integer: {t!r}")
    return t


def _finite(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{what} is not a number")
    try:
        number = float(value)
    except OverflowError:  # an int too large for a float
        raise ValueError(f"{what} is not a finite number") from None
    if not math.isfinite(number):
        raise ValueError(f"{what} is not a finite number")
    return number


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
    if run.get("lightgbm") != LIGHTGBM_VERSION:
        raise ValueError(f"an input was not run on LightGBM {LIGHTGBM_VERSION}")


def _check_pair(candidate: dict[str, Any], comparator: dict[str, Any], comparator_hash: str,
                rows_sha256: str) -> None:  # fmt: skip
    """X1 and B0s are the pre-registered configs, both counted on the subset's rows."""
    comp, cand = comparator["config"], candidate["config"]
    if seed_free_hash(comparator) != comparator_hash or tuple(comp["seeds"]) != B0S_SEEDS:
        raise ValueError("the comparator is not the pinned B0s config on its seeds")
    if list(cand["features"]) != [*comp["features"], *cross_keys()]:
        raise ValueError("the candidate's features are not B0s's followed by the cross keys")
    if _without(cand, "features") != _without(comp, "features"):
        raise ValueError("the candidate differs from B0s in more than its features")
    for r in (candidate, comparator):
        check_counted(r, rows_sha256=rows_sha256)
        if _trades(r) >= MIN_TRADES:
            _expectancy(r)  # stops needs this too: no_edge would read NaN as "has money"


def _malformed_is_refused[**P, R](f: Callable[P, R]) -> Callable[P, R]:
    """A missing or mistyped field raises `ValueError`, as every other refusal does."""

    sig = inspect.signature(f)

    @wraps(f)
    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        sig.bind(*args, **kwargs)  # a misused call stays a TypeError
        try:
            return f(*args, **kwargs)
        except (KeyError, TypeError, AttributeError) as e:
            raise ValueError(f"a malformed result: {e!r}") from e

    return run


@_malformed_is_refused
def stops(candidate: dict[str, Any], comparator: dict[str, Any], *, comparator_hash: str,
          rows_sha256: str) -> bool:  # fmt: skip
    """Outcome 1: X1 has no edge (`v2_gates.no_edge`), judged only on the pre-registered,
    counted X1 (checked against B0s as `wins` does)."""
    _check_pair(candidate, comparator, comparator_hash, rows_sha256)
    return no_edge(candidate)


@_malformed_is_refused
def wins(candidate: dict[str, Any], comparator: dict[str, Any],
         twins: Sequence[dict[str, Any]], *, comparator_hash: str, rows_sha256: str
         ) -> dict[str, Any]:  # fmt: skip
    """Whether X1 (`candidate`) wins against B0s (`comparator`), with the branch, the floor
    and the numbers posted on #132. Raises on inputs outside the pre-registered comparison."""
    if len(twins) != len(TWINS):  # zip(strict=True) would raise too, less clearly
        raise ValueError(f"need exactly {len(TWINS)} A/A twins, got {len(twins)}")
    _check_pair(candidate, comparator, comparator_hash, rows_sha256)
    for twin, seeds in zip(twins, AA_SEEDS, strict=True):
        if seed_free_hash(twin) != comparator_hash or tuple(twin["config"]["seeds"]) != seeds:
            raise ValueError(f"an A/A twin is not B0s's config on its pinned seeds {seeds}")
        check_counted(twin, rows_sha256=rows_sha256)
        if _trades(twin) >= MIN_TRADES:
            _expectancy(twin)
    x1_trades, b0s_trades = _trades(candidate), _trades(comparator)
    enough = x1_trades >= MIN_TRADES
    direction = candidate["direction_skill"]["lower"]
    if not (isinstance(direction, float) and math.isnan(direction)):
        direction = _finite(direction, "X1's direction-skill LB")  # NaN stays: weak, as v2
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

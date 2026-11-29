"""v3 proposal item 0 (#132): the counterfactual WAIT check, uncounted exploration on
development data. It runs both rules the proposal names:
- WAIT on B0's own P(FLAT);
- WAIT on the causal hour-of-day prior's P(FLAT), taken from earlier windows only. Trades
  with no earlier count for their hour are left out of this arm, and counted by fold.

Run: `uv run python docs/research/m04-v2-runs/wait_counterfactual.py <b0 full result .json>
<b0 .scored.jsonl>`.
- The full result is `scripts/walkforward.py evaluate`'s output, with
  `ev_proxy.trade_list` included; its sha256 is in `verdicts.json` as `full_result_sha256`.
- The scored rows' sha256 is there too, as `scored_rows_sha256`.

Neither file is committed: the trade list is derived HistData price data, and the scored
rows are 65 MB.

The script prints each input's sha256 (compare with `verdicts.json`), refuses a trimmed
result with no trade list, scored rows with a duplicate `as_of`, and any trade that matches
no scored row. For each rule it prints the quartiles of P(FLAT) at entry (mean P&L per
trade, win rate, and with a full result the gross side*move and mean barrier distance d),
and the kept mean when the top quartile is skipped.
"""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from statistics import mean


def _gross_and_d(part: list[tuple[float, dict]]) -> str:
    """Mean side*move (gross, before cost) and mean barrier distance d, when the trades
    carry them (a full result does; a synthetic test input may not)."""
    trades = [t for _, t in part]
    if not all({"side", "move", "distance"} <= t.keys() for t in trades):
        return ""
    gross = mean(t["side"] * t["move"] for t in trades)
    return f" gross {gross:+.3f} mean d {mean(t['distance'] for t in trades):.2f}"


def report(name: str, rows: list[tuple[float, dict]]) -> None:
    rows = sorted(rows, key=lambda r: r[0])
    q = len(rows) // 4
    if q == 0:
        sys.exit(f"{name}: fewer than 4 trades")
    print(f"{name}: trades {len(rows)} mean pnl {mean(t['pnl'] for _, t in rows):+.3f}")
    for i in range(4):
        part = rows[i * q : (i + 1) * q] if i < 3 else rows[3 * q :]
        win = sum(t["pnl"] > 0 for _, t in part) / len(part)
        print(f"  Q{i + 1}: n {len(part)} P(FLAT) {part[0][0]:.4f}-{part[-1][0]:.4f}"
              f" mean pnl {mean(t['pnl'] for _, t in part):+.3f} win {win:.2f}"
              f"{_gross_and_d(part)}")  # fmt: skip
    print(f"  skip Q4: kept mean {mean(t['pnl'] for _, t in rows[: 3 * q]):+.3f}")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: wait_counterfactual.py <full result .json> <.scored.jsonl>")
    for path in sys.argv[1:3]:
        with open(path, "rb") as fh:
            print(f"input sha256 {hashlib.sha256(fh.read()).hexdigest()} {path}")
    with open(sys.argv[1], encoding="utf-8") as fh:
        proxy = json.load(fh)["ev_proxy"]
    if "trade_list" not in proxy:
        sys.exit("the result has no trade_list: pass the full result, not the committed"
                 " trimmed one (verdicts.json full_result_sha256)")  # fmt: skip
    trades = proxy["trade_list"]
    with open(sys.argv[2], encoding="utf-8") as fh:
        scored = [json.loads(line) for line in fh]
    if dup := [k for k, c in Counter(r["as_of"] for r in scored).items() if c > 1]:
        sys.exit(f"{len(dup)} scored rows share an as_of: entries would be ambiguous")
    by_time = {r["as_of"]: r for r in scored}
    if missing := sum(t["entry"] not in by_time for t in trades):
        sys.exit(f"{missing} trades match no scored row")
    report("B0 P(FLAT)", [(by_time[t["entry"]]["probs"][2], t) for t in trades])

    counts: dict[int, dict[int, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for r in scored:
        counts[r["model_fold"]][datetime.fromtimestamp(r["as_of"], UTC).hour][r["label"]] += 1
    rows, no_history = [], Counter()
    for t in trades:
        r = by_time[t["entry"]]
        hour = datetime.fromtimestamp(r["as_of"], UTC).hour
        c = [sum(w[hour][k] for f, w in counts.items() if f < r["model_fold"]) for k in range(3)]
        if sum(c) == 0:
            no_history[r["model_fold"]] += 1
            continue
        rows.append((c[2] / sum(c), t))
    print(f"causal hour prior: {no_history.total()} trades have no earlier window"
          f" (by fold: {dict(sorted(no_history.items()))})")  # fmt: skip
    report("causal hour prior P(FLAT)", rows)


if __name__ == "__main__":
    main()

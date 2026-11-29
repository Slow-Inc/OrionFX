"""v3 proposal item 0 (#132): the counterfactual WAIT check, uncounted exploration on
development data.

Run: `uv run python docs/research/m04-v2-runs/wait_counterfactual.py <b0 full result .json>
<b0 .scored.jsonl>`.
- The full result is `scripts/walkforward.py evaluate`'s output, with
  `ev_proxy.trade_list` included; its sha256 is in `verdicts.json` as `full_result_sha256`.
- The scored rows' sha256 is there too, as `scored_rows_sha256`.

Neither file is committed: the trade list is derived HistData price data, and the scored
rows are 65 MB.

Each of B0's out-of-sample walk-forward proxy trades is matched to its scored row by entry
time and split into quartiles of B0's own P(FLAT) at entry. The script prints each
quartile's mean P&L per trade and its win rate.
"""

import json
import sys
from statistics import mean


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: wait_counterfactual.py <full result .json> <.scored.jsonl>")
    with open(sys.argv[1], encoding="utf-8") as fh:
        trades = json.load(fh)["ev_proxy"]["trade_list"]
    with open(sys.argv[2], encoding="utf-8") as fh:
        p_flat = {r["as_of"]: r["probs"][2] for r in map(json.loads, fh)}
    rows = sorted((p_flat[t["entry"]], t["pnl"]) for t in trades)
    print(f"trades {len(rows)} mean pnl {mean(p for _, p in rows):+.3f}")
    q = len(rows) // 4
    for i in range(4):
        part = rows[i * q : (i + 1) * q] if i < 3 else rows[3 * q :]
        win = sum(p > 0 for _, p in part) / len(part)
        print(f"Q{i + 1}: n {len(part)} P(FLAT) {part[0][0]:.3f}-{part[-1][0]:.3f}"
              f" mean pnl {mean(p for _, p in part):+.3f} win {win:.2f}")  # fmt: skip


if __name__ == "__main__":
    main()

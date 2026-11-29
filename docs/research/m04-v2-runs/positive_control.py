"""Positive control for the v2 gates (#132): a debug run, never counted.

It writes a copy of a debug-window export in which `M15.rsi` is replaced by the label's
direction (+1 UP, -1 DOWN, 0 FLAT) plus N(0, 1) noise (seed 7). The direction leg and the EV
proxy should then see an edge.

Run:
    uv run python docs/research/m04-v2-runs/positive_control.py <smoke.jsonl> <out.jsonl>
    uv run python scripts/walkforward.py evaluate --rows <out.jsonl> --config <smoke config>
        --out <leak.json> --resamples 2000 --floor-resamples 200 --debug

The 2026-11-29 run used the 2009 debug-window smoke export of `hd-xau-v4` and a smoke config:
the B0 transforms plus the nine H1 transforms, seeds 1-2, `min_data_in_leaf` 50, 300 rounds.
- With the leak: direction skill 0.465 (LB 0.441), 208 trades, expectancy +1.50, daily P&L
  LB +2.0.
- Without it: direction LB -0.146, 165 trades, expectancy -1.29.
"""

import json
import random
import sys

LEAK = {"UP": 1.0, "DOWN": -1.0, "FLAT": 0.0}


def main() -> None:
    rnd = random.Random(7)
    with (
        open(sys.argv[1], encoding="utf-8") as src,
        open(sys.argv[2], "w", encoding="utf-8", newline="\n") as out,
    ):
        for line in src:
            r = json.loads(line)
            label = r["barrier_labels"].get("H1x12")
            if label is not None and r["features"].get("M15.rsi") is not None:
                r["features"]["M15.rsi"] = f"{LEAK[label['outcome']] + rnd.gauss(0, 1.0):.6f}"
            out.write(json.dumps(r, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()

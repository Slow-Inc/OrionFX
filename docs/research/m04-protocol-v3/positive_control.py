"""Positive control for protocol v3 (draft §4, "Positive control"): a debug run, never counted.

A copy of v2's `m04-v2-runs/positive_control.py` (v2's run folder stays frozen) with the
target key, the noise level and the seed as parameters. With v2's settings
(`--key M15.rsi --sigma 1 --seed 7`) it writes v2's bytes (a test pins this).

It writes a copy of the same-rows subset (`scripts/cross_subset.py`'s output) in which
`--key` is replaced by the label's direction (+1 UP, -1 DOWN, 0 FLAT) plus N(0, `--sigma`)
noise; unlabelled rows are left unchanged. **What the control is meant to show**, once its
output is run through `scripts/walkforward.py`: that the trainer and the walk-forward path
read an `X.*` feature on cross-schema rows and learn from it, so the gates can see a known
edge through that path. **What it does not test:** whether the cross
features' values are right; that is the job of the `cross_market` unit tests and
`scripts/cross_coverage.py`.

Refusals (the output is written only if none fires):
- for a cross key, a row that is not on the subset (not `m04.transforms.v2`, or with any
  cross feature missing), so the control runs on the rows the arms run on;
- a run that injects nothing, so a control that tests nothing cannot be written;
- an output path equal to the input, or an output that already exists (a stale output
  could otherwise survive a refusal and be used by a later run).

It writes to a fresh temp file beside the output (`mkstemp`, so it can never be the input)
and moves it into place only when nothing was refused.

Run:
    uv run python docs/research/m04-protocol-v3/positive_control.py <subset.jsonl> <out.jsonl>
        --key X.XAGUSD.H1.log_return --sigma 1.0 --seed 7
    uv run python scripts/walkforward.py evaluate --rows <out.jsonl> --config <x1 debug config>
        --out <leak.json> --resamples 2000 --floor-resamples 200 --debug

If the injected key trips the trainer's leak check (`LEAK_SKILL`), `--sigma` is raised until
it does not, and the level used is recorded on #132 with the result.
"""

import argparse
import json
import os
import random
import sys
import tempfile
from pathlib import Path

from app.prediction.cross_market import CROSS_SCHEMA, is_cross_key, missing_cross_symbols

LEAK = {"UP": 1.0, "DOWN": -1.0, "FLAT": 0.0}


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("src", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--key", required=True)
    p.add_argument("--sigma", type=float, required=True)
    p.add_argument("--seed", type=int, required=True)
    args = p.parse_args()
    if args.out.resolve() == args.src.resolve():
        sys.exit("the output is the same file as the input")
    if args.out.exists():
        sys.exit(f"{args.out} already exists: remove it first")
    rnd = random.Random(args.seed)
    cross = is_cross_key(args.key)
    injected = 0
    fd, name = tempfile.mkstemp(dir=args.out.resolve().parent, suffix=".tmp")
    os.close(fd)
    tmp = Path(name)
    try:
        with (
            open(args.src, encoding="utf-8") as src,
            open(tmp, "w", encoding="utf-8", newline="\n") as out,
        ):
            for n, line in enumerate(src, 1):
                r = json.loads(line)
                if cross and (r.get("feature_schema") != CROSS_SCHEMA
                              or missing_cross_symbols(r["features"])):  # fmt: skip
                    sys.exit(f"row {n} is not the same-rows subset: run cross_subset.py first")
                label = r["barrier_labels"].get("H1x12")
                if label is not None and r["features"].get(args.key) is not None:
                    leak = LEAK[label["outcome"]] + rnd.gauss(0, args.sigma)
                    r["features"][args.key] = f"{leak:.6f}"
                    injected += 1
                out.write(json.dumps(r, separators=(",", ":")) + "\n")
        if not injected:
            sys.exit(f"no row has a labelled {args.key}: nothing was injected")
        tmp.replace(args.out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"injected {injected} rows into {args.key} (sigma {args.sigma}, seed {args.seed})")


if __name__ == "__main__":
    main()

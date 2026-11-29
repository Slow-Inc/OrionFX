"""Operator helper for the M04 run log under protocol v2. Run with the repo's uv env:

    uv run python <this> <db> register <protocol-v2.json>
    uv run python <this> <db> record <protocol hash> <config id> <config.json>
        <result.json> <ok|aa|failed>

The DB path is explicit and printed before any write, and `record` needs an existing log.
A record refuses a result whose rows sha256 is not the counted export, whose commit is
not an allowed one, or whose run settings are not the protocol's. The
config hash is seed-free (`RunRecord.config_hash`). A metric that is None or non-finite is
dropped, because the run log stores finite floats only; the result JSON keeps it.
"""

import json
import math
import sys
from pathlib import Path

from app.learning.trainer import LightGBMConfig
from app.learning.v2_gates import RUN_SETTINGS
from app.prediction.adapters import lightgbm_native
from app.storage.db import connect, migrate
from app.validation.protocol import Protocol
from app.validation.runlog import RunLog, RunRecord, RunStatus

COUNTED_EXPORT = "e8cc4ed499935acc59bf1bb7507ba857a32c9346c858a8ed66e6c74d15c96442"
ALLOWED_COMMITS = {"b703ebeff1424ab0b5e2b547d670fa23c22a1da3"}
"""Commits counted runs may run from (protocol v2 §5): the #199 merge. A later commit an
erratum allows is added here with that erratum."""


def main() -> None:
    db = Path(sys.argv[1]).resolve()
    print(f"run log: {db}", flush=True)
    if sys.argv[2] != "register" and not db.exists():
        sys.exit(f"no run log at {db}: register the protocol first")
    conn = connect(db)
    migrate(conn)
    log = RunLog(conn)
    if sys.argv[2] == "register":
        print(log.register(Protocol.model_validate_json(Path(sys.argv[3]).read_text("utf-8"))))
        return
    digest, config_id, cfg_path, res_path, status = sys.argv[3:8]
    cfg = LightGBMConfig.model_validate_json(Path(cfg_path).read_text("utf-8"))
    res = json.loads(Path(res_path).read_text("utf-8"))
    if res["rows_sha256"] != COUNTED_EXPORT:
        sys.exit(f"rows {res['rows_sha256']} are not the counted export {COUNTED_EXPORT}")
    if res["commit"] not in ALLOWED_COMMITS:
        sys.exit(f"commit {res['commit']} is not one counted runs may run from")
    if any(res["run"].get(k) != v for k, v in RUN_SETTINGS.items()):
        sys.exit(f"run settings {res['run']} are not the protocol's {RUN_SETTINGS}")
    if {k: v for k, v in res["config"].items() if k != "seeds"} != {
        k: v for k, v in cfg.as_json.items() if k != "seeds"
    } or res["config"]["seeds"] != cfg.seeds:
        sys.exit("the result's config is not this config file")
    seedless = {k: v for k, v in cfg.as_json.items() if k != "seeds"}
    ev = res["ev_proxy"]
    raw = {
        "brier_skill": res["brier_skill"]["point"],
        "brier_skill_lb": res["brier_skill"]["lower"],
        "direction_skill": res["direction_skill"]["point"],
        "direction_skill_lb": res["direction_skill"]["lower"],
        "trades": ev["trades"],
        "expectancy": ev.get("expectancy"),
        "daily_pnl_mean": ev["daily_pnl_mean"]["point"],
        "daily_pnl_mean_lb": ev["daily_pnl_mean"]["lower"],
    }
    metrics = {k: float(v) for k, v in raw.items() if v is not None and math.isfinite(float(v))}
    dropped = sorted(set(raw) - set(metrics))
    run = RunRecord(protocol_hash=digest, config_id=config_id,
                    config_hash=lightgbm_native.config_hash(seedless), code_sha=res["commit"],
                    dataset_version=res["dataset_ref"], seeds=cfg.seeds, metrics=metrics,
                    status=RunStatus(status))  # fmt: skip
    print(log.record(run), "dropped:", dropped)


if __name__ == "__main__":
    main()

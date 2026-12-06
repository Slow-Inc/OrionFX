# M04 training loop: how it works

Status: **LIVING** (2026-11-28). This is the operating manual for the autonomous training loop in PRD #120, under ADR 0001 and the research grant in `CLAUDE.md` → "Training-loop research autonomy". Each part is marked **[built]** (merged, with tests), **[planned #n]** (an open issue) or **[decision]** (designed here, not yet built). Update the marks when a slice merges. Never mark something built without the PR that built it.

## 1. The loop at a glance

```
 ┌───────────── data ─────────────┐   ┌──────────── research cycle (development data) ───────────┐
 │ historical M1 import [#128]     │   │ hypothesis → config → train per fold → evaluate per fold │
 │ live bars (CandleEngine) [built]│──►│   ↑                                         │            │
 │ MarketRecorder → M07 dataset    │   │   └──── findings (docs/research) ◄──────────┘            │
 │   snapshots/outcomes [built]    │   └──────────────────────────┬───────────────────────────────┘
 └─────────────────────────────────┘                              │ budget spent or a config passes
                                                                  ▼
 ┌──────────── claim (pre-registered protocol version) ───────────────────────────────────────────┐
 │ freeze protocol → power check → system backtest → open holdout ONCE → readiness (per subject)   │
 └──────────────────────────────────────────────┬────────────────────────────────────────────────────┘
                                                │ all tiers pass
                                                ▼
 ┌──────────── deployment (ADR 0001) ───────────────────────────────────────────────────────────────┐
 │ candidate → shadow predictions beside champion → auto-promote to Shadow/Demo → forward monitor  │
 │   ↳ degradation or drift → auto-rollback, and a new protocol version on forward data only       │
 └──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 2. Data layer

| Step | Mechanism | Status |
|---|---|---|
| Live bars | `CandleEngine` builds M5/M15/H1 from bid ticks and flags real gaps. With a `SessionSchedule`, scheduled breaks and weekends are not gaps. | [built] #29, #124 |
| Session schedule | `SessionSchedule` uses the New York zone and is DST-aware. `XAUUSD_NY_1700` is [PROPOSED]. `audit(schedule, bars)` checks it against the data. Each data source has its own schedule. | [built] #124. Per-source wiring: [planned #128] |
| Historical bars | Import M1 bars and resample to M5/M15/H1, with spread (if the vendor has it) and a **data-source** tag separate from LIVE/BACKFILL. Validation matches live bars, and chunks are resumable. Sources: `CsvM1Source` (generic format), `FirstRateGcSource`, `HistDataM1Source` and `DukascopyM1Source`. | [built #128] (#156, this branch) |
| Training source (bulk) | **HistData XAUUSD M1** (spot bid, from 2009), data source `histdata-xauusd-eudst` (`histdata-xauusd` names the pre-#193 clock and is retired: readable, never imported into, #195), schedule `XAUUSD_NY_1700`, by owner decision 2026-11-28. The file clock is **New York local time with DST** (America/New_York) to 2018 and **EST with DST on the EU dates** from 2019 (#193: in every 2019-2023 US/EU mismatch week the New York reading put the break an hour early), converted to UTC; HistData's FAQ says EST without DST, but a Colab cross-check against Dukascopy matched at +4 h in July and +5 h in January (2026-11-28), and a fixed-EST import put the break at 22:00 UTC all year. Ambiguous or non-existent local times refuse the file. No spread: the backtest's stressed spread applies; Dukascopy's median spread per (year, month, UTC hour) is a cost input only (`spread_profile`), never a feature. `HistDataFetcher` (page token, then the form POST; ≥ 3 s between requests; zips capped and read in memory, one expected CSV member) and `scripts/histdata_import.py`. Sealed like `dukascopy-xauusd`. | [built #128]; fetched and imported on Colab as `hd-xau-v2` (2026-11-28); `hd-xau-v2` to `v4` carry the pre-#193 clock and are superseded by `hd-xau-v5` (#193 clock; the counted export of protocol v2) |
| Spread source | **Dukascopy XAUUSD M1** (spot; bid OHLC, spread = ask close − bid close), data source `dukascopy-xauusd`, schedule `XAUUSD_NY_1700`, by **owner decision 2026-11-28** (free, public data may be used; HistData is the bulk corpus, Dukascopy the spread source and gap fill). `DukascopyFetcher` fetches one day file at a time, with a pause, backoff and a gitignored cache (`data/historical/dukascopy/`); `scripts/dukascopy_import.py` checks the price scale on a reference day, then fetches and imports. Dukascopy had been rejected on its terms; that reading is kept as history. FirstRate GC (`firstrate-gc`) stays as a reference source. | [built #128]; used for the HistData time cross-check, no bulk fetch |
| Sealed windows | Protocol v1 (#132) length rule, fixed 2026-11-28 before any data was read; fixed in protocol v2 (`docs/research/2026-11-29-m04-protocol-v2.md`, #132; pre-registered, owner certification pending): holdout `[2024-05-28, 2026-11-28)` (30 months), unread slice `[2023-11-28, 2024-05-28)` UTC; development data is 2009-01 → 2023-11 (HistData starts in 2009; the debug window is 2009, and the walk-forward runs 2010 → 2023-11-28). `require_unsealed` makes the historical import (`import_history`, #178), `export_dataset` and the `MarketRecorder` backfill refuse a real-source window ending after 2023-11-28 unless #132's `open_holdout` token is passed (and even then never the unread slice); the cost log never reads past it. An opened window must state its start, and the recorder checks each pass from its first bar, so recording the holdout needs a holdout-only dataset version: one that also holds development bars is refused at the unread slice and stays DEGRADED. A technique's lookback reading bars before a holdout `as_of` is a causal input, as a live feed would see; it is not an evaluation on the unread slice. `run_system_backtest` calls the same guard over its stepped window (#131). | [built #128, #131] |
| Cost log | `era_costs`: per calendar year, median close spread and median spread/ATR_M15, reported beside `STRESSED_COST`. Information only; never changes the V2 bound. | [built #128] |
| Viability (protocol §6) | `scripts/viability.py` (`app.validation.viability`): for each k in the grid (v1: {1.0, 1.25, 1.5, 2.0} at H1; v2: {5.5, 6, 7, 8} at H1×n via `--horizon-bars`), over every tradable M15 decision point of the era (default 2022-01-01 → 2023-11-28, refused past the seal), the tb.v2 label through the production `label_at` (d = k·ATR_M15) and the snapshot's ATR_M15 technique; FLAT/UP/DOWN shares, dual-touch and no-label rates, stressed cost/d median/p75/p90, overall, per year and per session (asia/london/ny). Pick: the smallest k with FLAT ≤ 60% and median cost/d ≤ 0.10, else non-viable. Bars are read once and served from memory; no snapshot is built. | Script [built #128]; the V1/V2 rule and pick [PROPOSED #132, PR #171]. Run on Colab 2026-11-29 from a manual copy of main `273db3b` (refetch imported again as `hd-xau-v2`): **non-viable** (`docs/research/2026-11-29-m04-v1-viability-rerun.md`); v2 (2026-11-29, `--horizon-bars`, k grid 5.5–8): **viable at H1×12, k = 5.5** on 2022–23 (`docs/research/2026-11-29-m04-v2-viability.md`); the `hd-xau-v4` rerun carried the pre-#193 clock; the `hd-xau-v5` rerun (#193 clock, `m04-v2-viability-v5/`) is the current result: **viable at H1×12, k = 5.5 on the pick era (2022–23) only**; the full-span median cost/d is 0.123 and fails V2; no-label 8.2% over 2009–2023 |
| No-trade minutes | FirstRate omits minutes with no trade. A run of ≤ 15 open-session minutes between two trades is filled flat at the previous close, volume 0; a bar made only of such minutes is flagged `NO_TRADE`, not `GAP`, and is labelled normally. A run never spans a scheduled closure. A longer run is a real gap, and so is a run that holds a row validation dropped. The import report lists every filled run's length. | [planned #128]; limit [PROPOSED] |
| Rolls | Only the **ratio-adjusted** continuous series is read (multiplicative back-adjustment: scale-free features are unchanged). Roll-crossing rows are kept. Roll dates are recorded per dataset version in `candle_rolls` from FirstRate's contract listing. | [planned #128] |
| Features | `build_feature_snapshot`, schema `m02.features.v2`, point-in-time, session-aware. | [built] #31, #124 |
| Per-bar dataset | `MarketRecorder` records one snapshot per closed bar (LIVE or BACKFILL) into `learning_snapshots`, in one transaction per pass. | [built] #108 |
| Outcomes | `BarLog.label_due` measures the move on the finest timeframe with bars closing at both ends. A row that cannot be labelled is marked once, point-in-time (`learning_unlabellable`). | [built] #108, #125 |
| Recorded predictions | Candidate and champion predictions per bar go to `learning_predictions`. They are learning data only and never trade. | [built] #109 |
| Export | `export_dataset` writes sorted, deterministic JSONL plus a hashed manifest. News is joined at `as_of` and leaking rows are purged. | [built] #110. Splitter folds, embargo and `available_at <= split.end`: [planned #128] |

**Rules for the data layer:**
- Data is point-in-time everywhere: a row uses only what was available at its `as_of`.
- Raw vendor data is never committed.
- FirstRate GC rules (planned until the data arrives; pre-declared in `docs/research/2026-11-28-xauusd-data-sources.md` §5):
  - Prices are futures **trades**, not bid, and have no spread: labels use the locked spread buffer (#129).
  - Adjusted prices are not tradable levels. Never compare them with the broker's spot prices; use scale-free features only.
  - Ratio-adjusted history is rescaled at every new roll, so a later download is a **new dataset version**, never an append.
  - Volume is contracts traded, not tick volume: normalise or exclude it per data source (#129).
  - No holiday calendar: CME holidays and early closes are reported as real gaps.
  - Before the first training run, check the import report (no bars in closed time, the unexpected gaps, the filled-run lengths) and the raw minute gaps against the 15-minute limit.
  - Price-unit quantities (the raw outcome `move`, a fixed spread or slippage buffer) are scaled by the cumulative roll factor in older history: express them in ATR or percent terms (#129).
- News features are only `news.assessment` rows recorded live. The LLM never re-interprets past news, because of look-ahead through its training cutoff.

## 3. Labels and features for training

| Item | Definition | Status |
|---|---|---|
| Triple-barrier label | `app/learning/labels.py`, `m07.labels.tb.v2`. One label per bar, the same for both sides. Barriers at the entry bid close ±d on the bid path, d = `TARGET_ATR`·ATR_M15 (the recorded snapshot's ATR at `as_of`). UP: a bar's high reaches the upper barrier first; DOWN: a bar's low reaches the lower one first; FLAT: neither within N expected slots of the session schedule, N = the forecast horizon's span (a scheduled closure is not a gap). No spread, slippage or commission inside the label, so it depends on bid prices only and a source without spreads labels as live bid candles do. A bar that opens beyond a barrier (a gap) crossed it first and is labelled by that barrier. Any other bar touching both barriers is AMBIGUOUS: no class label, left out of the export. The export manifest's `label_stats` records `dual_touch_count`, `dual_touch_rate` and `flat_share` per era (each split, and "all"). Read on the finest stored timeframe that measures it (M5 first) so dual touches stay rare. A missing bar before it resolves gives no label. `K` = `TARGET_ATR` is [PROPOSED]; the constants EV shares live in `app/core/bet.py`. tb.v1 (side-dependent, spread inside) was replaced before anything trained on it. | [done #129] |
| Stationary transforms | `app/prediction/transforms.py`, `m04.transforms.v1`. One `transform` (via `transform_from_store`) called by the dataset export and by the recorder for a model whose card reads that schema. Per timeframe: `(close−sma)/atr`, Bollinger position, `macd/atr`, MACD histogram/atr, `atr/close`, the log return, `spread/atr`, RSI/ADX/±DI scaled to 0..1; `sin`/`cos` of the UTC hour. Session and liquidity features from the gold bars, point in time and session-aware: distance to the previous session's high and low in ATR_M15, the previous session's London/NY volatility ratio (local 08:00–17:00 each), spread over its rolling median. `tick_volume` is excluded. Invariant to a rescaled price; all but `atr/close` and the log return also to a shifted one. | [done #129] |
| Offline/online parity | The recorder and the export share `transform_from_store` and read a version on one `SessionSchedule`: `SourceRegistry.resolve_schedule` gives a version bound to a data source its source's schedule (a different one given is refused). `MarketRecorder`, `export_dataset`, `prediction_labels` and `label_at` take `session` with no default, and the manifest records each schedule as `session:<schedule_id>` (XAUUSD: `XAUUSD_NY_1700`). Each exported barrier label carries `ends_at`, and a row joins a fold window only if every barrier label ends by the window's end, not just `as_of + horizon`. `prediction_labels` scores recorded predictions on the label version the export carries (`barrier_labels`). The raw `move` stays as raw data. | [done #129 for the recorder and the export; the evaluation path (`EvaluationEvidence`) [built #127]; the trading-path adapter is #157 item 2] |

**Certified by agent under owner delegation, 2026-11-28 (#129).**
- **Dual touches stay excluded.** AMBIGUOUS rows are left out. Labels resolve on the finest stored timeframe (`FINEST_FIRST`, M5 first), so dual touches should be rare, and the manifest measures the rate.
- **Pre-declared switch.** If the measured `dual_touch_rate` exceeds 1% in any era, the next label version adds AMBIGUOUS as a fourth class. That class is priced worst case for both sides: `EV = size·(d·(p_s − p_o − p_amb) − fills) − commission`. The switch is declared now and not built in tb.v2.
- **FLAT drift = 0 is a certified assumption.** EV prices a FLAT at zero drift, and a FLAT still pays the fills. The label keeps the real drift as data. Estimating E[move | FLAT] is backlog item 9.

**EV prices the label, and both are proxies (#129).** M05's EV for side s uses the forecast's calibrated class probabilities of `LABEL_VERSION` (p_s = up for a long, down for a short): `EV = size·(d·(p_s − p_opposite) − (spread + 2·slippage)) − commission`, d = `TARGET_ATR`·ATR_M15, the spread the decision-time one (the stressed cost in backtests). That is `size·d·(p_s − p_opposite − cost_over_atr)`: every cost once, on every outcome, a FLAT's drift taken as 0. One triple prices both sides. EV at each certain outcome equals what that outcome pays the side after the same costs (`tests/unit/decision/test_ev_label_alignment.py`). `cost_over_atr` is the per-era break-even and `STRESSED_COST` the pre-declared stressed cost. **The system has no per-position SL/TP (RSK-05):** real exits are the Emergency SL, the USD cycle Profit Target and basket trailing. The ±1·ATR label and EV are a proxy for that trade; only the system backtest (#131), which replays the real exits, can judge whether a model is usable.

## 4. Training

| Item | Mechanism | Status |
|---|---|---|
| Trainer | `app/learning/trainer.py` `train(rows, LightGBMConfig, fold=, dataset_ref=, code_commit=)` on an `export_dataset(transforms=True)` file: it reads the walk-forward fold's train window (rows whose `folds.train` lists it) and calibrates on that fold's test window (`folds.test`); purged rows and the sealed holdout are never read. LightGBM `multiclass` (softmax over UP/DOWN/FLAT), shallow and regularised; one booster per seed (default 5), averaged; rows weighted by label **uniqueness** (mean 1/concurrency over `as_of`→label `available_at`); no class rebalancing. Early stopping on the last 15% of the train split, purged of labels still open when it starts; the early-stopped booster is kept. `LightGBMConfig` is a frozen typed object; its canonical-JSON sha256 goes on the card. Leak checks before fitting: features must be M04 transform keys, and no single feature may predict the label almost perfectly (`LeakSuspected`, the future-feature canary). Offline, on floats; the runtime adapter stays Decimal at its boundary. XGBoost is not built. | [built #130] |
| Calibration | One temperature on the fold's test window (purged and embargoed by the export), fitted by weighted log loss through the adapter's own `calibrate`: softmax(log(mean of the seeds' probabilities) / T). Isotonic is **not built**: it needs n_eff ≥ ~10k on the calibration slice. | [built #130]; isotonic [not built] |
| Metric baseline | `app/learning/evaluation.py`: multiclass Brier and Brier skill against the **training fold's** class frequencies (`class_prior` on train labels), log loss, per-class reliability on equal-mass bins, classwise binned ECE behind an `ece=` estimator argument (the debiased estimator is #132's), MDA permutation importance by log loss on an out-of-sample slice (never MDI). These are the metric *functions*. The card's `validation` numbers are scored on the slice that fitted the temperature, so they are in-sample for T, not an out-of-sample claim; a per-fold out-of-sample metric needs a later fold or a replay. | [built #130]; debiased ECE [planned #132]; per-fold out-of-sample evaluation [planned #132] |
| Artifact | One weights file, format `m04.lightgbm.v1`, canonical JSON: class order, features, feature schema, label version, training cutoff, training record, the full config, the temperature, and one entry per seed `{seed, sha256, model}` where `model` is LightGBM's native `model_to_string` text. The card's `weights_hash` pins the file; each booster's sha256 is checked before `lightgbm.Booster(model_str=...)` parses it. Never pickle or joblib. | [built #130] |
| Card | `ModelCard.training_cutoff` and `weights_hash`: `predict` refuses any snapshot with `as_of <= cutoff`, so a model is never scored in-sample. `label_version` and `feature_schema` (the transform version). `ModelCard.training` (`TrainingRecord`): dataset ref, fold, config hash, seeds, library versions (lightgbm, numpy) and the code commit, passed in because a `git archive` has no `.git`. The cutoff is the latest `available_at` of every label read (train and validation). | cutoff and weights pin [built] #127; the other fields [built #130] |
| Trusted adapter | A reviewed module in an allowlisted package loads the weights only after checking them against the sha256 pinned in the registered card. One adapter serves many versions. `app.prediction.adapters.lightgbm_native` refuses a schema, label, feature list, class order, cutoff, seed list or config that differs from the card. `load_model(..., card=, weights=)` loads an adapter model on the live path (registered card, approval required); without them it still calls `build()`. | evaluation path [built] #127, see §10; live adapter load [built #130]; live wiring (`ChampionForecaster`, `ModelRoster`) [built #133], see §12 |
| Evaluation load | `load_model` is point-in-time since #126, so a model registered today is refused for every historical `now`. An explicit **evaluation load** is hash-verified, needs no eligibility, and no live path accepts it. | [built] #127, see §10 |
| Where it runs | Colab CPU high-mem. Probed at 8 vCPU, 50 GB RAM, 226 GB disk and 0.26 CU/h. The code arrives as a `git archive` of a pinned commit. The bundle is scanned for the secret shapes and known local secret values listed in §4a. The artifact, the manifest and the run log come back. Only the artifact and the manifest are hash-checked, verified and kept; a VM's files are never registered (a registered model is trained locally, #159). Every VM is stopped after use. Runbook: §4a. | [built] #134: runner, bundle scan, verified import of the files. The runner's job entrypoint does not call the #130 trainer yet. **Built (#159):** `colab_import.trusted_card` (slice 1, #241) checks a returned model's card locally, as a diagnostic; `local_training.train_and_register` (slice 2) trains the registered model locally from the pinned job (measured ≈ 1–2 min per fold worst case) and registers it as a candidate (supported modes SHADOW and DEMO, the trainer's; approval stays with a certified policy or the owner) through the `lightgbm_native` adapter path, with `DiskModelArtifacts` as the `ModelArtifacts` port. **Built (#159 CLI):** `python -m app.learning.local_training <job.json> --export <rows> --dataset-ref <id@v> --db <db> --evidence <ref>` binds `code_commit` to the running code as far as a checkout can (`running_commit`: `--repo` is the checkout's top level, clean in `CODE_PATHS`, every imported `app` module a file git tracks there, then its HEAD; not seen: changes after the import, a stale `.pyc` matching its source, third-party code shadowed through cwd or PYTHONPATH) and reads rows on newline bytes only (`read_rows`). **Not built:** wiring `DiskModelArtifacts` into the runtime roster; resumable stages. |

## 4a. Runbook: a training job on Colab [built #134]

**Run it.** The job spec is a `JobSpec` JSON (`app/learning/colab_job.py`). It holds:
- the protocol hash and the config;
- the local export path and its `dataset_hash`;
- the 40-hex code SHA;
- the seeds, the walk-forward `fold` (#159; default 0) and the entrypoint;
- the model id and version;
- `timeout_s`.

`bundle` adds `code_hash`, the sha256 of the bundled `code.tar`.

```
uv run python -m app.learning.colab_runner bundle spec.json data/bundles/<job> \
    [--repo .] [--exports data/exports]                                # scanned bundle
uv run python -m app.learning.colab_runner run data/bundles/<job>/job.json --db <scratch.db> \
    [--repo .] [--artifacts models] [--work data/colab_runs] [--min-cu 20]
```

- `bundle` writes three files and nothing else:
  - the export (`dataset.jsonl`). It must resolve inside `--exports` (a relative `dataset_path` is relative to `--exports`) and must not have a secret-shaped name. It must be UTF-8 JSONL, with one JSON object on every line;
  - `job.json`;
  - `code.tar`, a `git archive` of the code SHA limited to `backend/app`, `pyproject.toml` and `uv.lock`. The SHA must be committed.
- **Known local secrets.** Both commands load the secret-named environment variables, plus **every value** in `<repo>/.env`. Account data such as a login or a server name is not secret-named, so all `.env` values count. `.env` is parsed the way python-dotenv parses it: inline comments are stripped, and its escapes are decoded inside quotes. When the decoded value differs from the raw text inside the quotes, both are searched; the raw one is named `KEY (raw)`. Any value of 4 or more characters, raw or JSON-escaped, found anywhere in the bundle is a refusal. The refusal names the variable, never the value.
  - Expect false refusals when a `.env` holds a short or common value (for example `true`, a port or a host) that also occurs in the code or the data. Lengthen or rename the value; do not weaken the scan.
- `run` steps:
  1. Re-scans the bundle with the known local secrets, then uploads exactly the scanned bytes.
  2. Checks `code_hash`, and refuses a `code.tar` that is not byte-identical to a fresh `git archive` of the job's code SHA, taken from `--repo`. This proves that the **uploaded** archive is the pinned commit. It does not prove that the VM ran it: the returned manifest is written by the untrusted VM, so the artifact's provenance is **asserted by the VM, not attested**. A different git version could change the archive bytes; that case is a refusal, never a pass.
  3. Refuses a model version that is already registered, or whose `models/<id>/<version>/` directory already exists.
  4. Refuses when `colab usage` cannot be read, or shows less than `--min-cu`. `--min-cu` cannot be set below 20 or to a non-finite value. **Exit 3 is the CU-floor stop condition: report it to the owner, do not lower the floor on your own.** Any other refusal (a bundle refused at steps 1–3, or a return refused at step 7) exits 2 with `REFUSED: ...`.
  5. Starts a CPU high-mem VM. The driver (`colab_vm.py`) installs the locked deps with a pinned uv and runs the entrypoint.
     - The driver is uploaded from the **local checkout** that runs the runner. It is trusted, reviewed local code, not the pinned `code_sha`. Only `code.tar`, which holds the trainer and its deps, is pinned. Whatever the VM returns, including the manifest, is still verified as untrusted.
  6. Downloads the output tar and the run log, then always runs `colab stop`:
     - A `finally` runs it, and SIGINT, SIGTERM and SIGBREAK lead into that `finally`.
     - The stop runs in its own process group, so a second Ctrl-C does not kill it. It is retried once.
     - A signal that arrives during the stop is held until the stop is done. It is then raised as `RunInterrupted`, so nothing is kept.
     - The stop is attempted even when `colab new` failed, because a late failure can still have assigned a VM. If that stop also fails, the `new` error is raised (the real cause), with the recovery command attached as a note.
     - The `colab` CLI never receives a secret-named environment variable. A `colab usage` call through this filtered environment authenticated on 2026-11-28.
  7. Verifies the return locally, then keeps it (see below).
- **Hard timeout:** `timeout_s` bounds the whole remote run.
- **Verification.** The checks, in order:
  - **The tar.** `out.tar` must be at most 256 MiB, checked after the download. It must be a plain, uncompressed tar holding exactly `manifest.json`, `card.json` and `weights.json`, all regular files.
  - **The hashes.** Every sha256 must match the manifest.
  - **The binding.** The manifest must echo these job fields: job id, protocol hash, code SHA, `code_hash`, dataset hash, seeds, fold, config, entrypoint, and model id and version.
    - A bundle without `code_hash` is refused by the scan, before any VM starts. Re-bundle older jobs.
    - A job whose `code_sha` pins a commit from before this binding was extended is refused only after the VM has run. The VM-side binding comes from the pinned commit's `colab_vm.py`, so the mismatch shows up only in the returned manifest. Pin a commit that has this change.
  - **The card.** It must be a valid `ModelCard` for this job and must name the weights' hash. It may not claim anything the VM cannot prove: `supported_modes` must be exactly SHADOW (DEMO and LIVE are refused, and so is an omitted field, because the default is SHADOW+DEMO); `calibrated` must be false; there must be no `evidence_refs` and no `validation` metrics. Validation is recomputed only by trusted local code. A VM's card or weights are never registered: `local_training.train_and_register` (#159 slice 2) trains the registered model locally from the pinned job, and `colab_import.trusted_card` (#159 slice 1) only checks a Colab return against that job, as a diagnostic.
  - **The weights.** They must be JSON (a native model file is not accepted yet), and are never unpickled.
- **What happens on success:**
  - The verified files are copied to `models/<id>/<version>/` (registered models live apart, under `models/_registered/`).
  - A local `run.json` record is written beside them. It holds the job, the file hashes, the session, the forced `supported_modes`, `registered: false`, and the time.
  - **Nothing is registered.** The registry's `artifact_hash` must be what the trusted adapter loads (#130), so registration belongs to #130's `lightgbm_native` card and weights path. The runner's copy stays a diagnostic: a registered model is retrained locally from the job and its export (`local_training.train_and_register`, #159). The copied `card.json` is the VM's bytes, hash-pinned by the manifest, and passed the checks above (SHADOW only, no claims).
  - Any failure during the copy removes the directory.
  - `--db` is required. It is read only to refuse a version that is already registered; point smoke runs at a scratch DB.
- **Recovery after a hard kill** (which cannot be caught): run `colab sessions`, then `colab --config <work>/colab-state.json stop -s <session>`. The runner records its sessions in that state file, not in the default one. A `VmStopFailed` error means the VM may still be billing.
- **Smoke evidence (2026-11-28, run by the agent, stub trainer, scratch DB).**
  - **Normal run.** Commit `88d8e4d` ran with `timeout_s` 900.
    - The VM showed 8 CPUs, `MemTotal` 53467180 kB and Python 3.13.18. Locked deps were installed with uv 0.11.16.
    - The return was verified and registered. That is the behaviour before this change.
    - Wall time was 38.9 s inside the runner and 44 s end to end. An earlier run took 53 s.
    - The balance read 136.64 CU before and after. `colab usage` shows two decimals, so the spend was below 0.01 CU.
    - Afterwards, `colab sessions` reported "No active sessions found on server", with `Active assignments: 0`.
  - **CU floor.** `--min-cu 1000` was refused with exit 3, and no VM started.
  - **Hard timeout.** A real run at `24eea01`, with `timeout_s` 25, killed `colab exec` at the deadline. It exited non-zero after 32 s in total, registered nothing and left no session.
  - **What this proves.** The plumbing only; it is not a model result. Every change after `0ce391c` is unit-tested only and has not run a VM on Colab: the review fixes, the hardened scan, verification without registration, and the stop handling.

**What the scan refuses** (`scan_files`, tested on a bundle built from HEAD). It proves only what this list covers. It cannot find a secret whose shape and value it does not know.
- `.env` files, and a dataset export with a secret-shaped name;
- keys and certificates (`*.pem`, `*.key`, `id_*`), and anything named like a credential;
- SQLite stores (by name and by magic bytes), and a dataset that is not UTF-8 JSONL objects, which covers compressed files;
- key-like strings (private keys, AWS, GitHub, OpenAI/Anthropic-style, Google, Slack and Telegram tokens);
- the value of any secret-named local environment variable and of every `<repo>/.env` entry, raw or JSON-escaped;
- config keys that look like secrets;
- tests, frontend, docs, data, `.claude`, and any path outside the code allow-list;
- links and special files, and member paths that are absolute, contain `..` or `\`, or are not normalised.

The VM is given no broker, LLM or GitHub credentials. `--env` is never used, so no local environment is forwarded to the VM.

## 5. Evaluation tiers (always reported separately)

1. **Model metrics per fold:**
   - multiclass Brier skill against the train fold's class frequencies, log loss, per-class reliability and MDA feature importance [built #130, `app/learning/evaluation.py`];
   - ECE: binned classwise [built #130]; the debiased estimator and where the gate applies [planned #132];
   - direction accuracy with a block-bootstrap 95% CI over trading days;
   - precision at high confidence, with coverage;
   - per-regime buckets, each with `n`; thin buckets get no verdict. These last three: [planned #132]
2. **System backtest.** `DecisionLoop`, M06 and `FakeBroker` run over stored bars on a fresh DB per run. The clock follows bar availability. The model's forecast reaches M05 through a **model-backed evidence provider** (`EvaluationEvidence`); the snapshot is passed in, not rebuilt ([built] #127). Reported:
   - expectancy after costs, PF, max DD and trade count;
   - open positions at fold end and refused trades, reported separately.

   Two costs are measured, not assumed: M06's deal scan and the 30 s staleness rule after a DENY (#121). [built #131; independent review done, see §11]

   **A backtest is not a real-market result.** It is the system's behaviour on stored bars under the simplifications it lists, and never a profit claim.
3. **Shadow/Demo on the real market.** These are the same metrics on forward data. The only renewable evidence. [blocked #17]

The synthetic scenarios (`validation/scenarios.py`) are behaviour tests. They never count as edge.

## 6. The claim protocol (anti-overfitting)

A **protocol version** is a hashed record saved before the first run of a claim [built #132 machinery: `validation/protocol.py`, a full sha256 of canonical JSON; the certified values themselves live in the protocol document, not in code]. It holds:
- the targets [PROPOSED; certified by the owner];
- the configuration space and the iteration budget (20);
- the regime rule;
- the fold plan;
- the debug window;
- the **unread slice**;
- the holdout window.

Rules, adopted from mip-research (PRD #120):
1. **A window that has been read is development data.** Walk-forward scores used to choose a config are development scores. The holdout opens once, by a recorded step, and is development data afterwards.
2. **Count independent units.** CIs use block bootstrap over trading days, and every count states how many days and episodes stand behind it.
3. **Check power before spending a window.** Do not open the holdout, or start Shadow/Demo, if the pass rule cannot pass at that size.
4. **Correct for selection.** Compare against a baseline rerun on the same folds and seeds, and report best-of-N together with N.
5. **Compare in pairs against a noise floor.** An A/A run measures seed variance; a difference below it is "unconfirmed".
6. **Recompute independently.** A second implementation recomputes the metrics from the logs, and a train/serve skew check compares feature vectors.
7. **Retention.** A new version must not do worse than the previous one on a frozen benchmark period.
8. **Keep errata.** Evidence can be marked withdrawn, corrected, unconfirmed or superseded.
9. **Say who verified.** Every report states what was verified and by whom.
10. **Stop rule.** If the budget runs out before the targets are met, stop and report. Never lower the targets.

**What the #132 machinery builds** (built #132 machinery, not yet wired into a trainer or the system backtest):

| Rule | Mechanism | Status |
|---|---|---|
| Protocol record | `protocol.Protocol`, `protocol_hash`, `load_protocol(text, expected_hash)` refuses a document whose content does not hash to the expected value. | [built #132] |
| 1, 10 | `runlog.RunLog` (migration `0016_claim_protocol`). A run counts only under a registered protocol hash. N is the number of distinct config hashes with an `ok` or `failed` run. A new counted config past the budget is refused. `aa` and `bugfix-rerun` (with a bug note and fix SHA) are logged but never counted, and only for a config already counted. A config has one current result: a `bugfix-rerun` replaces it only when that result failed or is marked INVALID or CORRECTED, and never after the holdout is consumed, so reruns cannot be shopped for the best one. `open_holdout` records the single opening, for a counted config whose current result (its latest `ok` or `bugfix-rerun` run) carries no erratum; after it, no new config counts. Windows stay honest across versions: `register` refuses a new version whose holdout or unread slice overlaps a window another version has read (its debug window, or its holdout once opened), whose debug window overlaps a window another version seals (its unread slice, or its holdout while unopened), or whose unread slice and holdout cross another version's holdout and unread slice; `open_holdout` refuses a holdout another version already opened. An `aa` run must use a seed set its config has not run. | [built #132] |
| 2 | `claimstats.mean_ci`, `brier_skill_ci`: stationary or circular block bootstrap over days, one- or two-sided. | [built #132] |
| 3 | `claimstats.simulated_power`, `mean_lb_power`, `min_track_record_length`; `ece_sweep` with `ece_noise_floor_consistency` for the ECE gate (`ece_noise_floor`, `expected_binned_ece` for the binned estimator). | [built #132] |
| 4 | `claimstats.best_of_n` (the caller passes N as `RunLog.counted_configs`; the function checks only that N is not below the configs shown, and the wiring that passes it is planned), `deflated_sharpe`, `pbo_cscv`, `sign_test`, `holm`. | [built #132] |
| 5 | `claimstats.aa_noise_floor`, `compare_to_floor`. The caller states each metric's direction (`higher_is_better`), for `best_of_n` too, because the gates mix Brier skill with ECE and log loss. | [built #132] |
| 6 | `recompute.recheck`: a second implementation recomputes `brier_multiclass`, `top_label_accuracy`, `log_loss` and `brier_skill_multiclass` from per-prediction outputs and flags each mismatch. A metric logged under another name (the card's binary `brier`, `direction_accuracy`) is reported as unchecked, never compared. The train/serve skew check is not built. | recompute [built #132]; skew [planned] |
| 7 | The retention benchmark against the previous version is not built. Runs are never deleted (database triggers). | [planned] |
| 8 | `RunLog.add_erratum`: INVALID, WITHDRAWN, CORRECTED, UNCONFIRMED or SUPERSEDED, with a reason and a time. The run stays, and its budget is never refunded. | [built #132] |

The ECE estimators are stated in `claimstats`:
- `ece_sweep` is class-wise ECE_sweep (Roelofs et al. 2022), **L1**: one-vs-rest per class on equal-mass bins, using the largest bin count that keeps the observed frequency monotone, averaged over the classes.
- `ece_noise_floor_consistency` gives its noise floor by consistency resampling: labels are redrawn from the model's own probabilities, and the result is a set of quantiles (for example q50).
- `ece_binned` is the plug-in L1 at a fixed bin count.
- `ece_debiased` is Kumar, Liang & Ma 2019, the debiased **L2** calibration error. It is a secondary diagnostic only, because L2 is not on the L1 scale.

Which estimator a gate uses, and on which sample, is a protocol value.

**Readiness** is judged per subject: `EvidenceStore` qualifies only subjects common to every run [built #126]. `DEFAULT_POLICY` is uncertified, so the verdict is NOT_READY until the owner certifies thresholds.

## 7. Deployment and the closed loop (ADR 0001)

| Step | Mechanism | Status |
|---|---|---|
| Candidate | A model that passes every tier under a certified policy is proposed through `ModelLifecycle.propose_candidate`, then submitted to the loop (`Autonomy.submit`), which admits it to shadow only with the full evidence set. | [built] #61 (lifecycle); admission [built #133, not wired], see §12 |
| Shadow scoring | The candidate's recorded predictions run beside the champion's on live bars; only the champion's forecast is journaled. The comparison is paired on forward LIVE bars with a known tb.v2 label. | [built #133, not wired: nothing promotes yet], see §12 |
| Promotion | A **policy-bound system actor** (`SYSTEM_ACTOR`) promotes to Shadow/Demo only under the certified protocol hash with the full evidence set, once per candidate, after the pre-declared window. LIVE stays owner-only. | [built #133, not wired: nothing promotes yet], see §12 |
| Rollback | Automatic on a kill switch: back to the previous champion, or to no model (M05 waits). It never rolls forward to an unqualified model, and a killed model never comes back on its own. | [built #133, not wired: nothing promotes yet], see §12 |
| Drift | `psi` per feature above RETRAIN_PSI [PROPOSED] recommends a retrain (#61). Under a champion, PSI above the protocol's `autonomy.psi_max` kills it (§12). Retraining opens a **new protocol version** evaluated on forward data only. | psi [built] #61; kill switch [built #133]; retrain trigger [not built] |
| Independent safety | M06 checks registry eligibility itself, so whoever promoted a model or strategy, a missing, expired or revoked approval is refused. | [planned #121] (BLK-04) |

## 8. Research cycle (what the agent does on its own)

1. **Pick a question from the data.** For example: which features drift, which regime buckets are weak, whether a label horizon is wrong, or whether calibration is off.
2. **Write a short hypothesis** in `docs/research/` before running anything.
3. **Explore on development data only**, inside the declared budget.
4. **If it helps, ship it as a normal unit of work:** issue → TDD → T4 gates → PR. Generated code is untrusted until reviewed. It runs with no credentials.
5. **Turn a result into a claim** only through a new protocol version. The owner certifies any change to targets or thresholds; the agent may propose them, with evidence.
6. **Record the outcome either way.** Failures are evidence too, and wrong numbers go to errata.

## 8a. Research backlog (ordered; each item is an arm, never a shortcut)

Source: `docs/research/2026-11-28-m04-quant-upgrade-proposals.md`.

**Governing rule.** Every item below is an **arm** ablated against the V1 baseline on the same folds and seeds, under one pre-registered protocol version.
- **Shared budget.** All arms share the protocol's single iteration budget. Horizon, time decay, feature set and label type each count as configs.
- **One winner.** Only one winner per protocol version reaches the single-use holdout.
- **Baseline first.** Nothing here runs before the baseline exists (#127 → #130 → #132).

| Pri | Item | Where | Status |
|---|---|---|---|
| 0 | **EV and the label price the same event.** EV assumes a symmetric ±`TARGET_ATR`·ATR_M15 bet (`fusion.expected_value`). Triple-barrier barriers, the treatment of FLAT, the horizon and any meta-label P(win) must match it, or EV must change with them. | #129 | [done: tb.v2, literal EV, policy-0.5] |
| 1 | **Session and liquidity features** from the gold bars: distance to the previous session's high and low, the London/NY volatility ratio, spread anomalies. | #129 | [done] |
| 2 | **Uniqueness weights and time decay.** Pre-register whether claim metrics are weighted. Time decay is a hyperparameter inside the budget. | #130 | uniqueness weights [built #130]; time decay [planned] |
| 3 | **Horizon M15–H1 as configs.** Watch label overlap. | #130/#132 | [planned] |
| 4 | **Volatility-model WAIT gate.** Block-only, following the `NEWS_VETO` pattern. New evidence contract. Baseline is persistence plus the M02 regime rule. | #139 | [planned] |
| 5 | **Meta-labeling arm.** Predictor-port contract change. Needs an evaluation path for strategy eligibility over history (the same seam as #127). The dataset pins the strategy rule hash. | #140 | [planned] |
| 6 | **Cross-market data-only symbols** (XAGUSD and a USD proxy). Schema bump, never tradable, one session schedule per symbol. Admitted only with a live source. Measure the skew between the training feed and the serving feed. | #141 | [planned] |
| 7 | Yields, VIX and the pre-event countdown. Need point-in-time sources. | after #41 / OD-14 | [blocked] |
| 8 | Chart+News fusion and regime-specific ensembles, from Shadow data. | after #17, #41 | [blocked] |
| 9 | **Estimate E[move \| FLAT].** EV prices a FLAT at zero drift (certified assumption, #129). Measure the FLAT drift per era from the exported `barrier_labels` and, if it is material, propose a label/EV version that prices it. | after #130 | [planned] |
| — | **Model input to M06 trailing, TP or SL.** An owner decision, never a backlog item ("risk is independent of AI"). | owner | [not planned] |
| — | Deep learning or transformers on raw OHLCV. Deferred. | — | [not planned] |

## 9. Who decides what

| Decision | Owner | Agent |
|---|---|---|
| Targets, readiness thresholds, holdout window, policy certification | ✅ | proposes |
| Features, labels, model family, hyperparameters, pipeline code | reviews by PR | ✅ within the protocol |
| Promotion and rollback in Shadow/Demo | certifies the policy once | ✅ automatic (ADR 0001) |
| Real-money Live | ✅ only | never |
| External resources: MT5, Demo account, news licence | ✅ | — |

## 10. Design decisions from the tracer (#127)

All four were open before #127; each is now **[built]** in #127 (branch `feat/127-training-tracer`).

**1. Evaluation load path [built #127].**
- `load_for_evaluation(loader, registry, card=, weights=, module=)` in `prediction/engine.py`. It reads no eligibility. It refuses:
  - a card with no training cutoff;
  - a card that is not the registered one;
  - adapter bytes that fail the hash check (`ArtifactLoader.load_for_research`);
  - weights the adapter rejects.
- It returns an **`EvaluationPredictor`**. This is a distinct type, so the `LoadedPredictor` gate is unchanged. Only `predict_for_evaluation` accepts it.
- **Live paths refuse it:**
  - `predict` refuses it with its existing isinstance gate.
  - `MarketRecorder` refuses any non-`LoadedPredictor` at construction, whatever the provenance. Before, such a model was refused per bar inside `_predict` (counted in `refused`), never at construction.
  - `DecisionLoop` refuses `EvaluationEvidence` at construction. Its evidence signature `(now)` also differs from replay's `(now, snapshot)`, so mypy rejects the mix.
- **Limit:** a hand-written lambda that wraps an evaluation predictor defeats the runtime check. Only review catches that.

**2. Adapter and weights [built #127].**
- One reviewed adapter module per model family lives in the allowlisted package `app.prediction.adapters`. Today that is `barrier_softmax` (one three-class softmax head scoring the triple-barrier label) and `lightgbm_native` (#130, §4).
- It defines `build(card, weights: bytes) -> Predictor`. `load_for_evaluation` checks the weights with `verified_weights` (in `prediction/card.py`) before calling `build`, and the adapter checks again before it parses anything. It never uses pickle. In `barrier_softmax` JSON numbers parse as Decimals; `lightgbm_native` keeps its temperature as a string and checks it is finite and positive, and its config floats are only hashed.
- **Three pins per version, all immutable:**
  - the adapter source is the registered `artifact_hash`, the same for many versions;
  - the card's `weights_hash` pins the weights file;
  - the card itself is pinned through its manifest: `ModelCard.manifest()` adds `CARD_PIN` + `<sha256 of the canonical card JSON>` to `StrategyManifest.dependencies` whenever `weights_hash` is set. A card is no longer inside the hashed module, so an edited cutoff or `calibrated` claim is refused as "not the registered card".
- No contract schema changed: `ModelCard` is not in `docs/contracts`, and `gen_schemas.py` produced no diff.
- `load_model(..., card=, weights=)` (#130) builds an adapter on the live path from its registered card and pinned weights, with an approval required; without them it still calls `build()`. Nothing wires a live model provider before #133.

**3. Evidence provider input [built #127].**
- Replay's `EvidenceProvider` is `(now, snapshot) -> Evidence`. The step passes the snapshot it already built, with the session and techniques it used. `EvaluationEvidence(model)` is the model-backed provider; a refused prediction gives no forecast, so M05 waits. Given candles, it and `replay` read a version bound to a data source on that source's schedule (`SourceRegistry.resolve_schedule`), as the recorder and the export do; another schedule given is refused. A transform error (a schema mismatch, a programming error) stops the run; a bar gap is a None feature, which the model refuses.
- `DecisionLoop` keeps `(now)` for now: `journal_evidence` has about 20 call sites. Switch it when a live model provider is wired (#131/#133).

**4. Tracer fixture [built #127]** (`tests/integration/test_training_tracer.py`, `tests/support/tracer.py`).
- **Fixture:** seeded synthetic M5 bars on `XAUUSD_NY_1700` with trend legs of 18-36 h. M15/H1 are resampled from them. The import link is stubbed until #128.
- **Chain:** record (BACKFILL, `session=`) → label → export → bind the version to its source (`SourceRegistry.register`) → export M04 transforms and `m07.labels.tb.v2` with one walk-forward fold and a sealed holdout → train a three-class softmax on two transforms (`H1/M15.close_sma_atr`) on the fold's train window → temperature-scale on its test window → card (`label_version`) + JSON weights → `propose_candidate` → `load_for_evaluation` → `replay(session=)` on the sealed holdout with real `trend_following` → `EvidenceStore`.
- **Asserts:**
  - H1/M15 features set on the test fold and after both reopens;
  - every row labelled or marked unlabellable exactly at a closure;
  - at least one calibrated ENTER;
  - `NOT_READY` with `POLICY_UNCERTIFIED`.
- **Negative control:** with `session=None`, H1 ADX and M15 structure never come back, so the feature assertion fails.
- **CI-time deviations from "7+ days of M5":**
  - The library is the default one cut to the techniques the chain reads (`tracer.TECHNIQUES`): same ids and values.
  - M5 is stored only from the train split on, while M15/H1 history starts on the Sunday open, about 3.6 days earlier.
  - Measured locally (Windows): recording 2,760 M5 bars (about 10 trading days) with the full library took 42 s for the recorder alone; the tracer takes about 16 s (about 7 s of it is `transform_from_store`, which reads 600 M5 bars per row and per replay step) and the suite grows from about 49 s to about 69 s. CI runs only on pull requests, so no CI time exists yet.
- **After #129 (merged at `3b10ae3`, `m07.labels.tb.v2`):** EV is priced only from a forecast's class probabilities of the current `LABEL_VERSION`. The evaluation path applies the same rules as the live one (a card on another label is refused at load; a labelled model's forecast carries its class triple), and `EvaluationEvidence` feeds a transform model `transform_from_store`, as the recorder and the export do (train/serve parity). The tracer's ENTER fires under that EV with no threshold or fixture change, and every ENTER has a positive EV.
- **What the fixture does not exercise:** H1 MACD (not in the cut library), M5 history beyond about 2.5 trading days, and on the negative control only about 4 hours of M5 around the daily break (run both with and without the session on that window).
- **After #130:** the tracer runs once per adapter (`barrier_softmax`, `lightgbm_native`) on the same recorded and exported data and the same fold plan. The train window starts Thursday 14:00 UTC inside a rising leg and ends Monday 01:00, before the next turn (about 03:05); validation (the calibration slice) runs from 02:00 to 20:00 across that turn; the sealed holdout is unchanged. Why: the calibration slice needs more than one class (a one-class slice puts the temperature on its search edge, which the trainer refuses), trees need both legs in train, and a train window split evenly between two clean legs trips the single-feature leak canary (`LEAK_SKILL`). The softmax passes unchanged on this plan. The LightGBM config is tiny (4 leaves, 20 rows per leaf, 5 seeds). Both chains reach a calibrated ENTER with positive EV. Measured locally (Windows): the tracer file takes about 18 s.

## 11. System backtest (#131)

**Status:** [built #131]. A risk path: it runs `DecisionLoop`, M06 and the `FakeBroker`. Its independent review ran at 3f9f491; the major it found (no seal) was fixed in 4fb958d, and the delta reviews through a38c4c1 found no blocker or major. An unbound dataset version is unsealed here, as in the recorder: every sealed historical import binds its version (`import_history`), but `CandleStore.save` itself does not check the binding (#169). Module: `app/validation/system_backtest.py`; regime rule: `app/validation/regimes.py`; tests: `tests/integration/test_system_backtest.py`, `tests/unit/validation/test_regimes.py`.

**A backtest is not a real-market result.** Its numbers describe the system on stored bars under the listed simplifications. Only Shadow/Demo on the real market (#17) can confirm them, and none of them is a profit claim.

**Interface.** `run_system_backtest(candles, model=, strategies=, spec=BacktestSpec(...), code_sha=, protocol_hash=None, regimes=protocol_v1_draft, policy=DEFAULT_POLICY) -> SystemBacktestResult`.
- **Model.** Only an `EvaluationPredictor` is accepted, and a window that starts at or before the card's training cutoff is refused. A `LoadedPredictor` or a raw predictor is refused too.
- **Evidence seam.** `DecisionLoop` still refuses `EvaluationEvidence`. Its one override point is `_gather_evidence(now, snapshot)`, which the backtest's private `_EvaluationLoop` uses.
- **Run setup.** Each run gets its own in-memory database and `FakeBroker`. M06 is started in DEMO, and the strategies get DEMO approvals inside that database only. The real registry is never read or written, and no Manual Position exists.

**One step per driving bar**, at the bar's `available_at`:
1. Set the quote: bid = close, ask = close + spread.
2. Journal any due control command.
3. M06 ticks.
4. The loop decides.
5. M06 ticks again.

**M06 is used as it is.** No risk rule, threshold or exit was changed. Tests pin the Profit Target, the drawdown lock and the Emergency Stop through the harness; basket trailing and the AI exit (the CLOSE_ALL latch) are wired through the same engine but not yet tested here (#172).

**Costs (`BacktestCost`).**
- **Fills.** A fill is the bar close, worse by the spread on the ask side and by the slippage on every fill. Each deal pays commission.
- **`STRESSED` (the default).** Its values are read from `app.core.bet.STRESSED_COST`. A narrower bar spread never makes it cheaper: the spread is the larger of the bar's and the stressed one.
- **`modelled(unit)`.** It uses the bar's spread with a cost the caller supplies. Its values are TBD until Demo.
- **Ratio-adjusted series.** For a series like FirstRate GC (#128), `PriceScale` f(t) charges the fixed-dollar cost as cost × f(t).

**NO_TRADE bars (#128)** bring no quote. The last quote goes stale, so M05 decides nothing on such a bar and M06 refuses entries on it. Exits still run, at the unchanged price, so a NO_TRADE bar never triggers an entry or an exit by itself.

**Point in time.**
- Every bar read by the loop, the model and the experience log goes through a guard that fails the run with `LookAhead`. The setup read of the history window is filtered by open time and `known_at` instead.
- Regime tags see only trading days that have ended.
- Bars after the window do not change the output.

**Outputs.**
- The trade list, with the close reason and the regime tags at entry.
- Open positions at the end and M06's refusals, each reported separately.
- The daily P&L series on session days, zero days included, as the DSR/PBO input.
- Equity, max drawdown in USD and in %, and exposure.
- The summary: expectancy, PF, win rate, the trade-based DD and close-reason counts. `expectancy_ci(estimator)` is the CI hook: it receives the trade nets grouped by trading day.
- Per-regime buckets with `n` and trading days. A bucket under the floor (300 trades and 60 days, per the protocol draft) is `NOT_COVERED`: it has no verdict and is never listed as evidence.
- M05 decision counts, the steps on which the loop decided nothing, and the no-trade and seeded random-entry baselines (same exits, the model run's basket rate per flat step).
- `output_hash` over all of the above. The manifest records the code SHA, the card pin and weights hash, the dataset version, the cost mode and components, the protocol hash and the spec. The protocol hash is the caller's, and for a run with `opening=` it is the opening's: a different one is refused, so a holdout run always chains to the protocol that opened it.
- `validation_run()` produces the evidence record.

**Regime rule.** `protocol_v1_draft` implements protocol v1 §7: volatility and trend from trailing daily bars, NY session and era. The protocol is still a draft, so the classifier is pluggable. A dimension with less than 252 (+20) days of history is `unknown`. Stress windows and news are not bucketed: the draft gives no fixed boundaries, and there is no point-in-time calendar source (#41).

**Simplifications (listed in every result).**
- Fills happen at bar closes, so M06 checks the target, trailing and drawdown once per bar.
- The Emergency SL is not exercised: M06 never sets `OpenRequest.emergency_sl`, and the fake broker has no stops.
- M05's EV prices slippage at `bet.SLIPPAGE` (0.05), while stressed fills pay 0.10. Under a price scale, EV's commission uses the factor at the window start.
- Under a price scale, the USD results and M06's dollar thresholds (Profit Target, `max_spread`, trailing, drawdown) are in the series' adjusted units, not real dollars.
- There is no swap, margin call, partial fill, requote or extra latency.
- There is no news evidence.

**Measured (#121), on this machine.**
- **DENY staleness.** After a DENY, the next bar's first M06 tick reports positions again, so the 30 s staleness rule does not stall a bar-driven clock. A test pins this: every bar gets a decision.
- **Deal scan.** The per-tick cost of `deals_since(None)` is reported in `timings`. It is not hashed.
- **Speed.** On the tracer's real shape (`test_the_system_backtest_runs_the_tracer_model_on_the_session`: M5 driving, M15/H1 context, `XAUUSD_NY_1700`, the M04-transform model, `trend_following`, the full technique library), the backtest ran 190 steps across the daily break in about 7 s, or about 28 steps/s. That works out to roughly 1 h per year of M5 per run on this laptop, before Colab. On that run the loop decided on every step, and the break never stalled it. The M15 fixtures without context run at about 100 steps/s.
- **Cross-process determinism.** Three processes with different `PYTHONHASHSEED` values gave the same `output_hash`, random baseline included.
- **Random baseline.** It reports closed trades, positions still open at the end, and the equity change, so an open loser is never hidden. On the tracer run it closed 0 trades, held 1 position open at the end, and had an equity change of -15.30.

## 12. The autonomous champion/candidate loop (#133)

**Status:** [built #133]. A risk path (promotion, approval, the live forecast), so it needs an independent review before merge. **Nothing promotes today:** the `ClaimLedger` and `ModelArtifacts` ports are not wired to #132's run log, and a promotion needs a certified protocol. Who may certify one for Shadow/Demo is ADR 0002, pending the owner's approval (PR #171). Modules: `app/learning/autonomy.py` (the loop), `app/runtime/autonomy.py` (the runtime wiring), `app/learning/lifecycle.py` (the system actor), migration `0017_learning_autonomy.sql`. Tests: `tests/unit/learning/test_autonomy.py`, `tests/unit/learning/test_lifecycle_system.py`, `tests/integration/test_autonomy_runtime.py`. It is not wired into `serve` yet: that waits on the MT5 adapter (#17), like the recorder.

**SHADOW and DEMO only.** Every step acts as `SYSTEM_ACTOR` (`m07.autonomy`).
- The loop refuses any account mode outside SHADOW/DEMO. The mode is read through an injected reader, because `TradingConfig` cannot say LIVE today.
- The lifecycle refuses LIVE to the system actor. The system actor never replaces, restores, renews or withdraws an approval that names LIVE: the owner's Live champion is out of its reach.
- The loop never mints `x02:live-qualification:` and never saves a `ReadinessPolicy` (ADR 0002 Decision 2). Its policy ref is `protocol:<hash>`.

**Ports** onto #132's run log (`validation/runlog.py`, on main), not wired yet. **Who may certify:** `CERTIFIERS`, the owner only (ADR 0001); a protocol certified by anyone else is refused (`PROTOCOL_UNCERTIFIED`). ADR 0002 (PR #171) would add the agent, through a reviewed change after the owner approves it. **A winner against the owner's Live champion** is rejected (`CHAMPION_IS_OWNER_LIVE`), and a refused judgment never stops the pass.
- `ClaimLedger`:
  - `certified(hash)`, the registered, hash-verified protocol (`RunLog.protocol`) with its `certified_by` and its named values;
  - `holdout_consumed(hash)` (`RunLog.holdout_consumed`);
  - `claim(hash)`, the winning config hash and the model, system and holdout verdicts;
  - `spot_parity(hash, model_ref)`.
- `ModelArtifacts.files(model_id, version)`: the card, the weights and the adapter module (the local import of #134).

**The numbers come from the protocol, never from code.** The loop reads these named values of the certified protocol (`autonomy.<name>`). A missing or unparseable value refuses the whole policy, so the loop does nothing. Proposed values for protocol v1, which carry no certification yet:

| Name | Proposed | Source |
|---|---|---|
| `label_version`, `feature_schema` | `m07.labels.tb.v2`, `m04.transforms.v1` | §3, §4 |
| `modes` | `SHADOW,DEMO` | ADR 0001 |
| `shadow_min_days`, `shadow_min_resolved` | 90, 300 | protocol v1 §9 (Shadow: ≥ 3 months, ≥ 300 signals) |
| `shadow_max_days` | 120 | [PROPOSED] |
| `min_brier_gain` | TBD | [PROPOSED]; must sit above the A/A noise floor (§6 rule 5) |
| `cusum_k`, `cusum_h` | TBD | protocol v1 §4 item 19 leaves them to #133; [L] evidence, to be set before Shadow |
| `ece_max`, `ece_min_resolved` | TBD, 300 | [PROPOSED]; the G2 noise floor at the live n_eff should set `ece_max` |
| `psi_max` | 0.25 | protocol v1 §9 kill switch |
| `psi_window_days`, `psi_min_rows` | 5, 300 | [PROPOSED] |
| `demo_expectancy_floor_usd`, `demo_min_cycles` | TBD, 300 | §9 (Demo: ≥ 300 trades); the floor is the Demo-measured cost, TBD until Demo |
| `approval_ttl_hours`, `renew_within_hours` | 168, 24 | [PROPOSED]; a dead-man's switch |

**Admission to shadow** (`Autonomy.submit(version, protocol_hash=, mode=)`). It is refused, with every reason recorded, unless all of these hold:
- the protocol is the active one, registered and certified;
- the holdout is consumed;
- the claim is the card's own config (`card.training.config_hash`), with the model tier, the system tier and the holdout passed;
- spot parity passed;
- `label_version` is `LABEL_VERSION` and the policy's (None is refused), and `feature_schema` is the policy's;
- the per-subject readiness verdict for Demo passed (ADR 0001 decision 2), from a Shadow/Demo readiness path that mints no live-qualification ref;
- the card is the registered one;
- the version was never submitted before.

An admitted candidate gets a SHADOW-only approval (`ModelLifecycle.shadow`) until `shadow_max_days`.

**Shadow beside the champion.** The recorder records the roster (`MarketRecorder.use_predictors`): the champion and every shadowing candidate, LIVE or BACKFILL by the bar. Only `ChampionForecaster` journals a `prediction.generated`, and only for the champion pointer's model, so a candidate never feeds M05 and never trades, whatever its mode approval. `champion_only` wraps `journal_evidence` and drops any forecast that is not the current, approved champion's.

**Judging, once** (`Autonomy.step`). At the first step where `shadow_min_days` have passed and `shadow_min_resolved` paired labels exist, the admission checks run again (a changed protocol refuses). Scores are LIVE predictions with a known tb.v2 label, after admission, paired on the bars both models predicted. The candidate must beat the champion's Brier by `min_brier_gain`; with no champion it is the window's climatology.
- A win promotes for `modes`, with an approval of `approval_ttl_hours`.
- A loss or a refusal rejects.
- A window that ends without enough labels expires.

Either way the version is done: no re-peeking, and no second submission.

**Kill switches** (on the champion, from its tenure on; on top of M06's own lock):
- CUSUM of the per-bar Brier above the Brier it was promoted on (else its card's validation Brier);
- binned ECE above `ece_max` on at least `ece_min_resolved` labels;
- PSI per card feature above `psi_max`, between the window before its tenure and the latest one. A feature missing from one window kills too;
- realised DEMO expectancy per closed cycle below the floor, in DEMO only;
- the champion's files missing.

A breach rolls back to the previous champion if its approval is still valid and names no LIVE. Otherwise it withdraws to no model, and M05 waits. A killed model is disabled, off the champion stack and already submitted, so it never comes back on its own.

**Renewal.** A clean champion is renewed within `renew_within_hours` of expiry, and only if it has resolved LIVE predictions in the last TTL. If the scheduler or the feed stalls, the approval lapses (`approved_until`), `predict` refuses, and M05 waits.

**Scheduler entry point.** `AutonomyWorker.tick()`, on its own connection and cadence like `MarketRecorder` and `NewsWorker`:
1. read the account mode;
2. `Autonomy.step`;
3. refresh the recorder's roster.

It never raises. A refusal (no certified policy, a mode outside SHADOW/DEMO) reports DEGRADED health and does nothing. A fault reports DOWN and backs off for 5 minutes [PROPOSED]. Wiring for `serve`, once #17 lands: run `MarketRecorder`, `ChampionForecaster` and `AutonomyWorker` on their cadences, and give `DecisionLoop` `champion_only(journal_evidence(conn), ...)` as its evidence.

**Operator view.**
- `Autonomy.status()` gives the champion, its tenure start, its approval expiry, the shadowing candidates with their admission time, and the latest records.
- Every step is an append-only row in `learning_autonomy`. Its JSON body records the action, the actor, the protocol hash, the account mode, the evidence refs, the champion and its approval before and after, the reasons and the metrics.
- The lifecycle adds its own audit lines: `learning.promote`, `learning.rollback`, `learning.withdraw`, `learning.renew`, `learning.shadow` and `learning.shadow_end`. The loop's are `learning.autonomy.<action>`, all with actor `m07.autonomy`.
- The worker's health is `health.updated` with component `M07.autonomy`. Its detail lists what the step did, or why it refused.
- To stop the loop, stop calling `AutonomyWorker.tick()`. The champion's approval then lapses within the TTL. To stop the model at once, the owner withdraws or rolls back through `ModelLifecycle` as `owner`.

**Open items.**
- **#132 adapter.** `RunLog` records neither the holdout's verdict nor which config it was opened for, so `ClaimLedger.claim` has nothing to read until #132 adds them.
- **Spot parity.** It needs the spot feed (#17).
- **Artifact store.** `ModelArtifacts` is the local import of #134.
- **The proposed values.** The TBD values above must be certified in the protocol before the first Shadow run.
- **Statistics.** The win rule is a plain Brier margin. A day-block LB on the paired difference (#132 `claimstats`) should replace it once that lands.
- **M06's own model check.** M06 does not check model eligibility on an intent yet (BLK-04, #121), so the champion-only rule rests on the forecaster and `champion_only`.
- **PSI cost.** For a transform model, PSI recomputes `transform_from_store` for every recorded bar in both windows, so keep the cadence coarse.

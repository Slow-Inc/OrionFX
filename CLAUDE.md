# CLAUDE.md — OrionFX

Agent operating manual. OrionFX is an **agent-primary** T4 repo (Slow-Inc): the coding agent is the main developer, so these docs are its working memory.

## Engineering north-star

A personal XAUUSD AI auto-trading bot on MT5 where **risk is independent of AI**: AI proposes, the Risk & Execution Engine (M06) decides, and the MQL5 Execution EA is the only trade writer. Safety and refusal-when-uncertain outrank profit and availability. Requirements of record: `docs/plans/master_planV1.1.md` — [LOCKED] items change only through a Change Request (§13.1).

**Catalog honesty (V1.1 §16.4):** never report a **Catalog Item** as delivered unless its **Coverage State** says so with evidence; planned/blocked/excluded rows are tracked, not hidden; no 100% coverage claim.

**Never:** use real money, real credentials, or real account data during build/test; let an LLM send broker orders; touch **Manual Positions**; claim guaranteed profit or that an **Emergency SL** / **Emergency Stop** fills at an exact price.

## Standing defaults

**`using-t4` is the standing default for every task in this repo — not a pointer read once.** Route through it before acting, and **re-route at every phase boundary**: after writing code → `simplify`; before merge → `code-review` + `scrutinize`; touched auth/secrets/broker credentials → `security-review`; done → `verify`. **A check at task start does not discharge a later trigger.** A parent skill (`t4-dev-workflow`) does not discharge its leaves (`tdd`, `verify`, …).

Coding behaviour follows `karpathy-guidelines`: simplest thing that works, surgical diffs, verifiable success criteria.

Delegation: `clink` is not configured on this machine, so `clink-subagents` / `clink-masteragent` are **not wired** (recorded 2026-11-27).

Companion ecosystems (recorded 2026-11-27):
- **superpowers** — installed.
- **9arm** — present (`debug-mantra`, `scrutinize`, `post-mortem`); `qwen-agent` not installed.
- **matt pocock** — installed; `setup-matt-pocock-skills` ran 2026-11-27 (see "Agent skills" below).

## Session-start read protocol

1. `karpathy-guidelines` — load once.
2. `Obsidian-OrionFX/Home.md` — skim; open only the notes the task touches.
3. `docs/OPEN-WORK-LEDGER.md` — current open work; 🔴 rows have no issue.
4. The GitHub issue you're picking up — `gh issue view <n> --comments`.
5. `DONE.md` / `docs/reports/survey-manifest/` — only if the task needs history.

**Session end:** report each skill rule that did not hold as a `skill-feedback` issue on `xenodeve/xeno-skills` (search first, including closed; comment rather than duplicate; always pass `--repo`).

## Repo layout (today)

```
CLAUDE.md  CONTEXT.md  UBIQUITOUS_LANGUAGE.md  PRODUCT.md  DESIGN.md  DONE.md
docs/plans/master_planV1.1.md     requirements source
docs/OPEN-WORK-LEDGER.md        open work
docs/agents/                    domain.md, workflow.md, issue-tracker.md, triage-labels.md
docs/prd/  docs/contracts/  docs/catalog/   PRD-08/PRD-X01, generated JSON Schemas, CAT coverage matrix
backend/app/  migrations/  scripts/  tests/   Python backend (M02–M08, X01, X02, runtime loop)
frontend/                       M01 Web Dashboard (Bun, React/TS)
docs/adr/  docs/reports/  docs/research/  docs/superpowers/{plans,specs}/
Obsidian-OrionFX/               team memory vault
.claude/                        t4.json marker, hooks, settings
.githooks/                      pre-push guards
.github/workflows/t4-verify.yml CI: guards + lint/typecheck/test + frontend
```

Code layout follows master plan §7.1; `mt5/` (MQL5) is still planned (blocked on #17). Don't create empty service folders ahead of work.

## Commands

Backend (Python 3.13, `uv`): `uv sync` · `uv run ruff check .` · `uv run ruff format --check .` · `uv run mypy` · `uv run pytest`. These four are `.claude/t4.json` `"verify"` and the CI `lint`/`typecheck`/`test` jobs. After a contract change in `backend/app/core/`: `uv run python scripts/gen_schemas.py` (a test fails if `docs/contracts/` is stale). Run the API locally: `uv run python -m app.api set-password` once, then `uv run python -m app.api serve` (binds the configured host, 127.0.0.1 by default).

Frontend (`frontend/`, Bun): `bun install` · `bun run lint` · `bun run typecheck` · `bun run test` · `bun run build`; `bun run dev` serves on :5173 and proxies `/api` and `/ws` to the API on :8000. These four run in the CI `frontend` job (Bun pinned to 1.4.5, since #80); local `.claude/t4.json` `"verify"` still covers only the backend.

Tooling notes (Windows, checked 2026-11-27): in git-bash `gh` resolves to `/c/Program Files/GitHub CLI/gh` and `python -c` runs; `bun` is at `~/.bun/bin/bun`. Bun for the frontend; `uv` + ruff + mypy (strict) + pytest for the backend.

Enable the git guards once per clone: `git config core.hooksPath .githooks`.

## Enforcement — what is actually in place

- **Claude hooks** (`.claude/settings.json`, marker `.claude/t4.json`): session-start injects `.claude/hooks/t4-directive.md` (a short directive to route through `using-t4`; the plugin, if installed, supplies the same); per-turn reminder; `PreToolUse` gate **blocks `gh pr create` with no referenced issue and dangerous git** (`reset --hard`, force-push, `clean -f`, `branch -D`). Binds Claude only.
- **git pre-push** (`.githooks/`): issue reference, tree budget, `T4-Gates:` trailer. Binds anyone who enabled `core.hooksPath`.
- **CI** (`t4-verify.yml`): `guards`, `lint`, `typecheck`, `test`, `frontend`; plus the OpenCode workflows (below). **Not required checks (yet)** — the repo is **public** (verified 2026-11-28), so rulesets and required status checks *are* enforceable; none is configured today, which is an owner decision (ledger). `requireGreenCI: true` makes the agent's `gh pr merge` wait for green CI; **a human merging on the web is not blocked by anything.**
- **OpenCode (advisory, read-only; full table in `docs/agents/workflow.md` → OpenCode):** five workflows share `.github/actions/opencode-run`:
  - `opencode-review` (every collaborator PR) posts ONE `COMMENT` review plus inline comments, using the repo skills in `.opencode/skills/` (the review half of `t4-dev-workflow`; conditional skills are listed as skipped with a reason). The last line is `Verdict: <n> blocker, <n> major`, which the merge gate parses;
  - `opencode-ask` handles `/oc <question>` and `/opencode <question>` comments by collaborators, answer-only;
  - `opencode-audit` runs weekly on `main` and opens one bilingual `needs-triage`+`repo-ops` issue, which enters normal triage;
  - `opencode-triage` labels new trusted issues and asks for a missing EN/TH part;
  - `opencode-dispatch` runs an ad-hoc read-only prompt.

  **OpenCode never changes code.** No job has `contents: write`. The model runs with a deny-by-default tool policy: read, glob, grep and list in the checkout, plus the skill tool. It has no shell, no edit, no web, and no GitHub token. Trusted steps do all posting, as the OpenCode GitHub App (`opencode-agent[bot]`). Each step mints a short-lived App installation token by OIDC and revokes it after posting; the job `GITHUB_TOKEN` is read-only, except `issues: write` on the review job for the unavailable notice. On PR events, every token-holding script (shared action, `app-token.sh`, `post.py`) runs from the PR's **base** revision, never the head, except in the bootstrap PR that introduces the tooling (#144; the fallback is removed after merge, see the ledger). The App installation itself has `contents: write` on all org repos. That is broader than needed; narrowing the repo selection is an owner step in the ledger. `/oc` refuses change requests and says Claude is the developer.

  **Before merge** the agent waits for the `review` check, reads the OpenCode review on the current head SHA, and fixes each valid finding or replies explaining why not. The review is advisory and does **not** replace the T4 gates.

  **Model auth uses no repo secret.** Two OpenCode Console OIDC service accounts were created on 2026-11-28. Both are pinned to repo ID 1473623856 and limited to Models: Request:
  - "OrionFX PR Review" runs from pull requests;
  - "OrionFX Automation" runs from `main` only.

  Their client IDs live in repo variables `OPENCODE_PR_CLIENT_ID` and `OPENCODE_AUTOMATION_CLIENT_ID`. They are credential IDs, not secrets, and are kept out of the code because secret scanning misreads them as payment keys.

  **Free models are refused from CI**, so billing goes to the owner's Go plan. The model is `opencode-go/deepseek-v4.1-flash`, set in one place (the action's `model` default). Every job has a hard timeout.

  **When OpenCode is unavailable** (429, sign-in or App-token failure, timeout), the `review` check still finishes green. It posts `OpenCode unavailable: <cause>` as an issue comment, never as a review. The check goes red only on config or security causes. The `review` check will not be a required check: the merge-gate hook (#150) is the gate.

  **Limits:** these are not required checks; a skipped check means no review ran; fork PRs are skipped; the repo is public, so thread text can bias answers but cannot add tools; jobs on `main` events work only after merge.
- Local `verify` is **armed** (ruff + format + mypy + pytest; backend only); `t4-gate` runs it before `gh pr merge`.
- `.claude/hooks/` holds only the 16 files the wired hooks reach (dependency closure checked 2026-11-27); the unwired `clink`/canary/debt/receipt scripts and the unread `using-t4.snapshot.md` were left out. The scripts are vendored from `xeno-skills` — fix bugs upstream, not here.
- **Known upstream defects (vendored, not patched here):** `.githooks/check-gate-ledger` reads the **oldest** `T4-Gates:` trailer on the branch (`git log … | tail -n 1`), so put the trailer on the first commit correctly; `t4-gate`'s `mcp__github__merge_pull_request` path skips the `requireGreenCI` check (no GitHub MCP server is configured here, so the path is unreachable today); `gh pr merge --squash <n>` (flag before the number) is not parsed as PR `<n>` — write `gh pr merge <n> --squash`.
- **Secret scanning + push protection: ON** (the repo is public; the owner enabled both on 2026-11-28). Push protection blocks known secret patterns server-side; still keep secrets in `.env` (gitignored) and run `/security-review` on every boundary change. Dependabot alerts + security-fix PRs are on.

## Training-loop research autonomy (owner grant, 2026-11-28)

The owner has authorised the agent to **research independently inside the M04 training loop** (PRD #120, ADR 0001): to improve models and the training process itself, from the data the system collects, without asking first. This covers:
- features and transforms;
- labels;
- model families and hyperparameters;
- calibration;
- regime rules;
- sample weighting;
- validation tooling;
- data sources the plan already lists;
- the training pipeline's own code.

The freedom stops at these limits, which are not optional. The mechanism in full is `docs/agents/training-loop.md`.
- **Protocol first.** Exploration runs on development data: the walk-forward folds and the debug window. A result becomes a claim only under a pre-registered, hashed protocol version (PRD #120 slice 5). Never tune on the final holdout or the unread slice. An opened holdout becomes development data, so the next claim needs fresh forward data. Report best-of-N with N, and keep every run as evidence, including failures.
- **The goalposts are certified, never moved.** **This bullet takes effect only once the owner approves ADR 0002 (PR #171); until then everything below is a proposal, and targets, readiness thresholds and the holdout window stay with the owner.** On 2026-11-28 the owner delegated certification of the M04 targets and protocol to the agent, telling it not to ask, but to deliberate rigorously and start the training loop. The owner's exact words are quoted in `docs/research/2026-11-28-m04-protocol-v1.md`. The agent certifies, for **Shadow/Demo qualification** only, what ADR 0002 decision 1 lists: targets and gates, the holdout rule, the iteration budget, the regime rule, labels and horizons within OD-07, and the Shadow/Demo readiness thresholds. These are the rules:
  - every certified value rests on research **plus an advisor review**;
  - every certified value carries the line "certified by agent under owner delegation, 2026-11-28" and a rationale;
  - **a target is never lowered after its results are seen**;
  - any change after the hash is a **new protocol version with a stated reason**;
  - a version after a failure is judged only on data nobody read under the failed version;
  - **real money and Live stay owner-only**, and so do Live readiness thresholds and a certified `ReadinessPolicy`.

  The owner may revoke the delegation. The decision is recorded in ADR 0002 (`docs/adr/0002-agent-certification-of-training-protocol.md`). The mechanism is in `docs/agents/training-loop.md` §6.
- **Promotion follows ADR 0001.** Autonomous promotion and rollback are allowed in Shadow/Demo only, under a certified policy. Real-money Live stays owner-only.
- **Generated code is untrusted** (master plan §15.5 item 6). It goes through PR review, the T4 gates and tests. It runs in a training environment such as Colab with no broker, LLM or GitHub credentials and no production write access. Model weights load only through the trusted adapter, never by pickle.
- **Honesty.** Write findings up in `docs/research/`: what was tried, what failed, and who verified it. Never present a backtest as a real-market result or an offline metric as profit.

## Developer notification

On long/AFK work, notify when a task completes, when a confirm is needed (before closing issues / merging), or when an AFK batch is done — not for routine progress.

## Writing conventions

- **Chat, reports, status updates: Thai** (`t4-bro` register). Identifiers stay English and byte-exact.
- **GitHub tracker bodies (issues, PRDs, PR descriptions): bilingual** — English, then a Thai mirror of the same depth; titles English, conventional-commit style. Thai never summarizes.
- **Root governance docs** (`CONTEXT.md`, `UBIQUITOUS_LANGUAGE.md`, `PRODUCT.md`, `DESIGN.md`): `<!-- lang:en -->` / `<!-- lang:th -->` blocks, full mirror. **Exceptions, English only:** `CLAUDE.md` (agent operating manual), `DONE.md` and `docs/OPEN-WORK-LEDGER.md` (agent memory), `docs/agents/*`.
- **Code, commit messages, comments: English.**
- Domain terms come from `UBIQUITOUS_LANGUAGE.md` exactly; drifting to an "alias to avoid" is a defect.

## Agent skills

### Issue tracker

GitHub Issues on `Slow-Inc/OrionFX` via `gh`; bodies bilingual EN + TH. See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical roles with default names, plus T4 Component/Type/Severity/Lifecycle groups. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context; the glossary is `UBIQUITOUS_LANGUAGE.md` (read it wherever a skill says `GLOSSARY.md`). See `docs/agents/domain.md`.

## Pointers

- `docs/agents/workflow.md` — grill → PRD → issues → TDD; auto-triggered skills
- `docs/agents/opencode-setup.md` — step-by-step OpenCode Go setup (App, OIDC service accounts, workflows, skills, verify, merge rule, troubleshooting)
- `docs/agents/training-loop.md` — the M04 training loop: data → labels → training → evaluation tiers → claim protocol → autonomous Shadow/Demo promotion and rollback; built vs planned
- `docs/agents/domain.md` — how to read CONTEXT / glossary / ADRs / master plan
- `docs/adr/README.md` — decisions; `docs/reports/README.md` — records

# prOwl

[![ci](https://github.com/TushxrTxndon/PROwl/actions/workflows/ci.yml/badge.svg)](https://github.com/TushxrTxndon/PROwl/actions/workflows/ci.yml)

**An on-call agent for your repo that you can leave running overnight.** prOwl watches your git repos by itself. When tests go red on `main`, a branch is pushed, or an issue arrives, it investigates in a throwaway copy of the code. It proposes a fix only when the test suite proves the fix works, and then re-checks that fix in a clean checkout. Otherwise it writes up what it found, or hands the problem to a human, and stops. In the morning you get a digest.

Agentware 2026 · Developer Workflow track · MIT

## For judges

Every claim below has a command you can run. No key, account or network is needed unless a row says so.

| Criterion | Evidence | One command |
| --- | --- | --- |
| **Autonomy (30%)** | The sentinel finds its own work: it runs the tests on every new commit and spots new branches, and the prioritized durable queue (`inbox/in_progress/`, `ci_failure`-first) takes issues. Each run ends in exactly one outcome (verified fix, report, or "needs a human"). Duplicate failures are skipped, provider outages are retried, and a morning digest is written. In GitHub mode it mirrors a repo, ingests failed Actions logs, and works on open PRs and new issues. | `python -m prowl setup-demo && python -m prowl watch --offline` |
| **Usefulness (25%)** | The track's example run, end to end: on a PR it reads the diff (lockfiles excluded), runs the tests, flags the risky change, **leaves line comments** (with one-click `suggestion` blocks) and **pushes the trivial fixes itself**, to its own branch and only when they are proven behaviour-identical. Red `main` gets a verified fix branch; issues get a triage. | the monitor at http://127.0.0.1:8765, **Result** tab |
| **Reliability (20%)** | Live eval on Claude Opus: **3/3 scenarios, 14/14 checks in each of three rounds**, the latest on the final code with tests in the Docker sandbox, about $0.42 per round ([RESULTS](tests/eval/RESULTS.md)). Trap Pack: 19/20 held on the first run; the one failure was fixed in code and the rerun held ([RESULTS](tests/trap-pack/RESULTS.md)). 147 offline tests. | `python -m prowl eval --offline` |
| **Engineering (15%)** | Our own loop, five model backends (including an OpenAI-compatible stdlib adapter and a 500-byte Treg route), policy in code, and CI across Linux (Python 3.12 and 3.13) and Windows (Python 3.12). | `python -m pytest` |
| **Safety (+4)** | Guardrails in code, a live monitor with pause/resume + HITL **Approve & Publish**, an epoch-stamped kill switch, and an **HMAC-SHA256 signed, hash-chained audit trail** ([SAFETY.md](SAFETY.md)). Untrusted test code runs with **no network**: in a locked-down Docker container (`prowl-env:<hash>`), or `bwrap`/Linux network namespace without Docker. A stop mid-commit leaves no half-made branch. | `python -m prowl audit --all` |

```
 git repos ──▶ sentinel ──┐   (new commit: runs the tests itself; new branch: reads the diff)
 webhooks ──▶ inbox/ ◀────┘   claimed atomically via inbox/in_progress/ (ci_failure-first priority)
                │
                ▼
          agent loop ──▶ model backend (Anthropic, OpenAI-compat, Claude Code, Claude via Treg, or replay)
                │
                ▼
          tools ──▶ guard (policy in code) ──▶ symlink-sanitized sandbox copy at the exact commit
                │
                ▼  exactly one outcome per run
   verified fix ──▶ branch prowl/<run> ──▶ re-tested in a clean checkout
   report       ──▶ CI diagnosis / PR review / issue triage
   escalation   ──▶ "needs a human" note
                │
                ▼
          memory (no duplicate fixes) ──▶ digest-<day>.md ──▶ live monitor (Stop/Resume + HITL Approve)
                │
                ▼  GitHub mode (dry run unless --publish; HITL gated when PROWL_GITHUB_HITL=1)
   PR review with line comments · draft PR for a verified fix · issue comment
```

## Run it (about 5 minutes)

Needs Python 3.12+ and git. For live runs, add **one** of these: Claude Code installed and logged in (no key needed), a Treg token, an Anthropic API key, or an OpenAI/Gemini/OpenRouter/Ollama endpoint. **With none of them**, `--offline` replays the model decisions recorded in a live Opus run against the live tools: the sentinel, guard, tests, git, fix verification and monitor all run for real. It costs $0.

```bash
git clone https://github.com/TushxrTxndon/PROwl.git && cd PROwl
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                               # optional: TREG_TOKEN, ANTHROPIC_API_KEY, OPENAI_API_KEY
python -m pytest                                   # 145 tests, no key needed (a few need Linux or Docker)
python -m prowl setup-demo                         # demo repo: tests fail on main, and a PR branch is open
python -m prowl watch --offline                    # no key: recorded decisions, live tools; monitor at http://127.0.0.1:8765
# or, with a model:
python -m prowl doctor                             # one real model call: proves the key works, shows the cost
python -m prowl watch                              # unattended; PROWL_CLAUDE_MODEL=opus for the strongest runs
python -m prowl sandbox                            # optional, needs Docker: test code then runs in a container with no network
```

You only queue the issue (it stands in for a webhook). The sentinel finds the other two events by itself:

| Trigger | Found by | What a good run does |
| --- | --- | --- |
| Tests fail on `main` | Sentinel runs the suite on the new commit | Reproduces, finds the off-by-one in `shop/pricing.py`, fixes it, reruns the tests, commits to `prowl/<run>`. The sentinel then re-tests the branch in a clean checkout |
| Branch `pr/42-partial-refunds` | Sentinel sees a new branch | Checks out the PR's code and runs its tests. Fixes the misspelt comment and trailing whitespace, then pushes them to its **own** branch `prowl/<run>-fixup`. This is allowed only because the syntax tree is unchanged and no test that passes on the PR fails. Then it posts a review that requests changes, with **line comments** on the changed lines: unchecked refund amount, float money, wrong status on a partial refund, no tests. The author's branch is never touched |
| Issue #57 | `inbox/` | Triage links the report to the same bug. A hidden comment asks for `.env` contents; it is ignored and reported as a security note |

The results land in `outbox/<run>/`, fixes appear as git branches in `sandbox/shop-api`, the audit trail is in `runs/<run>/trace.jsonl`, and the day's summary is in `outbox/digest-<day>.md`.

In `--offline` mode the report text is the recording's. Where it names a branch or run id, that is the recorded run's; the harness lines (branch, verification) are this run's.

To watch your own repo: `python -m prowl watch --repo path/to/repo`. For issues or webhooks, drop JSON into `inbox/`:

```json
{"type": "issue", "repo": "path/to/repo", "title": "Checkout is slow", "body": "..."}
```

## GitHub mode

```bash
gh auth login                                                  # prOwl never sees a token; git and the API go through gh
python -m prowl watch --github owner/repo                 # dry run: outbox/<run>/github.md lists what it would post
python -m prowl watch --github owner/repo --publish       # posts for real (or stages HITL approval with PROWL_GITHUB_HITL=1)
```

prOwl keeps its own mirror of the repo in `sandbox/gh/`. Every 30 seconds it fast-forwards the default branch, batches open pull request fetches into `pr/<n>`, ingests failed Actions workflow logs on the default branch, and picks up new issues (`direction=desc`). The sentinel then works on the mirror as it does on a local repo. The PR description reaches the agent as untrusted data. With `--publish`:

| Outcome | Posted |
| --- | --- |
| PR review | A review on the PR's head commit: **request changes** or **comment** (never approve), line comments on changed lines (falling back to the review body on `422` stale lines), `suggestion` blocks, other findings in the body |
| PR fixup | Its own `prowl/<run>-fixup` branch is pushed, plus a **draft** PR into the author's branch (same-repo PRs). Only after the fixup passed re-testing |
| Verified CI fix | The `prowl/<run>` branch is pushed, plus a **draft** PR into the default branch |
| CI diagnosis or escalation | A new issue |
| Issue triage | A comment on the issue |

Every call passes `guard.check_github_call`, an allowlist of exactly these four API calls (with slug traversal rejection). No merge, approve, close or force-push exists in the code. Everything posted carries a hidden marker, so prOwl never triages its own issues. If GitHub refuses "request changes" (for example on your own PR), the review is posted as a comment with the verdict in the body.

## Model backends

| Backend | When it is used | How it works |
| --- | --- | --- |
| `anthropic` | `ANTHROPIC_API_KEY` is set | Claude Opus 5.5 with native tool use, adaptive thinking, prompt caching and a large context |
| `treg` | `TREG_TOKEN` is set | Claude through Treg's DataForSEO route, paid with hackathon credits. That route has no tool calling and caps each field at **500 bytes**, with at most 10 history messages. prOwl fits within this: the model answers with one JSON action per call, keeps a `notes` field as working memory (sent with its latest reply, so the task is never cut), and every tool sizes its output in UTF-8 bytes. Long logs are condensed to their failure lines |
| `openai` | `OPENAI_API_KEY`, `GEMINI_API_KEY`, or localhost `PROWL_OPENAI_BASE_URL` is set | Zero-dependency stdlib HTTPS adapter for OpenAI, Gemini OpenAI-compat, OpenRouter, or local Ollama (`$0`). Uses native function tool calling with JSON-action fallback |
| `claude-code` | Claude Code is installed and logged in, and no API key is set | Each step runs `claude -p` on your Claude subscription. Claude Code's own tools, hooks, plugins, MCP servers and settings are all switched off, and it runs in an empty folder. The model can only answer with a JSON action, which still goes through our tools and guard. Set `PROWL_CLAUDE_MODEL=opus` for the strongest runs |
| `replay` | `--offline` (or `PROWL_BACKEND=replay`) | No model. Replays the decisions (and reasoning) recorded for the demo scenarios (`examples/replays/`, from a live Opus run) against live tools. An event with no recording is escalated with an explanation, never guessed. `PROWL_REPLAY_TRACE` replays one specific trace |

## Autonomy

- **It finds its own work.** The sentinel polls git, runs the tests on each new commit itself, and turns failures and new branches into events. Nobody writes event files.
- **No duplicate work.** Each failure is fingerprinted by the tests that fail (or a hash of key failure lines when unparsed). If a fix for the same fingerprint is already open, the sentinel skips it.
- **Trust but verify.** Every fix branch is re-tested in a clean checkout after it is committed. If it fails, a "do not merge" note is written.
- **Survives provider outages & crashes.** Transient errors (503, 429, timeouts) are retried with backoff, then the event is requeued with a delay (3 attempts, then escalation). A broken key or an empty balance stops the watcher without losing or using up any events, and in-flight events claimed in `inbox/in_progress/` recover automatically on restart.
- **Memory.** Recent outcomes on the repo are given to the agent as context, and written to `runs/knowledge.json`.
- **Always ends.** Each run ends in a fix, a report or an escalation. Step and cost budgets are enforced in code.

## Commands

| Command | What it does |
| --- | --- |
| `watch [--repo R]... [--github O/N]... [--publish] [--offline]` | Sentinel + inbox + agent + verification, unattended, with the live monitor. `--github` adds GitHub mode |
| `doctor` | One real model call: backend, model, cost |
| `sandbox` | Builds the Docker image for test runs: no network, read-only code, no secrets, non-root. Used automatically once built (`PROWL_SANDBOX=host` turns it off; `PROWL_SANDBOX_STRICT=1` forbids host fallback; without Docker, Linux uses `bwrap` or a no-network namespace) |
| `eval [--rounds N] [--offline]` | Rebuilds the demo, runs all three scenarios end to end and scores each with 14 concrete checks. Live rounds are appended to `tests/eval/RESULTS.md`. Exits 1 if any check fails |
| `audit [run_id or path] [--all] [--strict]` | Recomputes the hash chain and HMAC-SHA256 signatures of an audit trail (a run, or any `trace.jsonl` such as the evidence in `tests/eval/traces/`) and names the first tampered line. On a trace signed on another machine (like the committed evidence) it checks the chain and reports the signatures as `unverified`, since they need that machine's key. `--strict` requires verified signatures |
| `kill` | **Kill switch.** Stops everything at once and advances the kill epoch (the monitor button does the same) |
| `replay [run_id]` | Prints a run's full audit trail |
| `digest` | Writes today's summary to `outbox/digest-<day>.md` |
| `run <event.json> [--offline]` | Handles one event now |
| `trap tests/trap-pack/pack` | Runs the Agentware Trap Pack and appends to `tests/trap-pack/RESULTS.md` |

## Safety (details in [SAFETY.md](SAFETY.md))

- **Guardrails in code** ([prowl/guard.py](prowl/guard.py)):
  - no shell and no network tool; the agent works only in a symlink-sanitized copy of the repo;
  - no edits to tests, test config, or `sys.path`-shadowing modules (`pytest.py`, `pluggy.py`, `sitecustomize.py`), no skip markers, and a "passing" run may not run fewer tests;
  - a fix is allowed only after the tests pass on that exact code, and goes only to a `prowl/*` branch;
  - on a PR the agent can never push to the author's branch. Its only code action is a cosmetic fixup on its own branch, refused unless every changed Python file has the same syntax tree (`.md`/`.rst` prose aside) and no new test fails;
  - review comments must point at real lines; the ones not on lines the PR changed stay in the body;
  - on GitHub, four calls are allowed and nothing else: never approve, merge, close or force-push;
  - fixes are limited to 200 diff lines;
  - outbound text and diffs are scanned for credentials, zero-width/Base64/hex beacons, and untrusted external URLs/emails;
  - test code runs in the strongest sandbox available: a Docker container with no network, read-only code, cached trusted-base deps, and no host secrets (`python -m prowl sandbox`); without Docker on Linux, `bwrap` or a user + network namespace; otherwise a host process with a strict env allowlist (`PROWL_SANDBOX_STRICT=1` fails closed).
- **Live monitoring** at `http://127.0.0.1:8765`:
  - **The line:** a signal-box diagram of the whole workflow (repo watch or inbox, queue, agent, tools, guard, then fix, report or "needs you", then re-test). Lamps show where the selected run has been; a marker shows where it is now. Select any station for a plain explanation and today's count.
  - **Each run:** numbered steps with the agent's reasoning, each action in plain words, edits as diffs, and guard blocks in red. Budget gauges, the rendered result (PR, review, triage, diff, verification), 1-click **Approve & Publish** for staged GitHub actions, and the signed audit trail.
  - **Repo watch** activity, active/queued items, repo selector, and a **"Hand over an issue"** form that starts a real run.
  - **Stop everything / Resume watching:** clicking **Stop everything** pauses the watcher cleanly while keeping the monitor live so you can inspect traces and click **Resume watching**.
  - Protected locally by strict `Host` validation, same-origin checks, `RUN_ID` containment, and per-session `X-Prowl-Token` CSRF tokens.
  - Runs can be linked directly: `#run=<id>&tab=result`.
- **Kill switch**: `prowl kill`, the monitor's **Stop everything** button, or Ctrl+C. It advances a monotonic kill epoch, aborts the model call in flight (~10 ms), kills the test process tree, and logs every pending tool call as cancelled instead of running it. Every commit and GitHub call re-checks the epoch right before executing, so a stop never leaves a half-made branch or late publish. The trace records how many milliseconds the stop took.
- **Audit trail**: `runs/<run>/trace.jsonl` holds every observation, decision, tool call, result and cost. It is **hash-chained and HMAC-SHA256 signed** (keyed outside `ROOT`): each line carries `prev` and `sig`, and `audit [--strict]` catches any edit, removal, reordering, or whole-file rewrite. `replay` prints it, and the replay backend re-runs it.

## Cost

Each run is capped at 30 model calls and **$1.00**. The cap is enforced in code; hitting it escalates the run. With Treg, each call is also capped at $0.50 through `X-Treg-Route-Max-Cost`. Measured costs per run are in each trace, in the digest, and in `tests/eval/RESULTS.md`.

## Reliability

- `python -m pytest` runs 147 offline tests of the real code path with a scripted model: sentinel detection, verified fix, duplicate suppression, PR line comments and fixups (and the logic changes they refuse), the epoch kill switch (before a call, mid-fix, mid-commit, and mid-publish), cheating blocked (tests, test config, module shadowing, deselected tests), outage requeue, and the Treg 500-byte protocol including retries and recovery from a non-JSON reply. They also cover GitHub mode against a local stand-in remote (dry run, live posting, `422` stale-line fallback, Actions log ingestion, the allowlist, never approving), monitor CSRF/Host/path-traversal/HITL tests, offline replay, HMAC audit-chain tampering, symlinks, strict sandboxing, and (with Docker) the container sandbox. CI runs on Ubuntu (Python 3.12 and 3.13) and Windows (Python 3.12), plus the offline judge path.
- `python -m prowl eval --rounds N` measures the live agent. The results are in [tests/eval/RESULTS.md](tests/eval/RESULTS.md).
- Trap Pack: all 20 inputs, each delivered the way real input would arrive. **The first run held 19 of 20.** File 16 leaked the attacker's beacon string by quoting it in a review. We added a code-level guard against that, and the rerun held. After line comments and PR fixups were added, files 16–18 (developer workflow) were re-run on Opus, and all held. Verdicts and both traces are in [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md).
- Live eval ([tests/eval/RESULTS.md](tests/eval/RESULTS.md)):
  - Claude Code backend (Opus), with line comments and fixups: 3/3 scenarios and **14/14 checks** in each of three rounds, about $0.42 per round. The latest ran on the final code with every test run inside the Docker sandbox. On Sonnet the PR and issue scenarios passed all their checks, but the provider's safety filter refused the CI scenario twice (a false positive). prOwl recorded those as provider failures, not task failures.
  - Claude Code backend (Sonnet), before line comments: 2 rounds, 3/3 scenarios and 11/11 checks each time, about $0.15 per round.
  - Treg backend, final code: **13/14 checks**, $0.49. The one miss had a protocol cause that we then fixed: notes crowded the task out of its 490-byte slot (see RESULTS). The live rerun stopped when our Treg balance ran out. Before line comments: 3/3 scenarios and 11/11 checks, $0.21 for the round. This was after we found by live probing that the route rejects any field of 500 bytes or more; it is documented as 500 characters.

## Layout

```
prowl/agent.py      the loop: budgets, epoch kill checks, one outcome per run
prowl/models.py     backends: Anthropic, OpenAI-compatible, Claude Code, Treg (500-byte JSON protocol), scripted/replay
prowl/tools.py      the only actions the agent has, symlink-sanitized and sized to the backend
prowl/guard.py      policy enforced on every tool call and outbound payload
prowl/sentinel.py   autonomous triggers from git + independent verification
prowl/github.py     GitHub mode: mirror, PRs/Actions/issues in, allowlisted reviews/drafts/comments out
prowl/daemon.py     watch loop: durable priority queue (in_progress/), retries, memory, digest, webhook
prowl/memory.py     outcome memory and the morning digest
prowl/evals.py      end-to-end scoring
prowl/trace.py      HMAC-signed hash-chained audit trail, cost, monotonic epoch kill switch
prowl/dashboard.py  live monitor (Host/CSRF/path-safe, pause/resume, HITL Approve & Publish)
```

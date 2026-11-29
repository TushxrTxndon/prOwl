# prOwl

[![ci](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml/badge.svg)](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml)

**The night shift for small teams with no on-call rota.** When `main` goes red at 2 a.m., a pull request waits a day for its first review, or an issue lands with nobody to read it, prOwl picks it up by itself. It reproduces the problem in a sandbox with no network, fixes or reviews it, proves the result with tests, and leaves it on GitHub for a person to merge. It never merges, never approves, never touches the author's branch, and one button stops it mid-step.

[Watch the 2:28 demo](docs/demo.mp4) · [Explore the recorded pull request review](https://tushxrtxndon.github.io/prOwl/site/) · Agentware 2026 · Developer Workflow track · MIT

![A recorded GitHub pull request review with its published verdict, draft fixup, and six-stage timeline](docs/walkthrough.png)

## Seen working on a real repository

On 29 November we created [prowl-playground](https://github.com/TushxrTxndon/prowl-playground), a small invoicing library with its own tests and CI, broke it three ways, and left prOwl watching it. Nobody touched the keyboard between each break and its result. Every link below was posted by prOwl.

| We broke | What prOwl did, unattended | On GitHub | Time, cost |
| --- | --- | --- | --- |
| A "speed-up" commit on `main` made rounding wrong: 2 of 9 tests failed | Noticed it 11 s after the push, reproduced it in Docker, traced it to Python's banker's rounding, fixed it in one line (9/9 passing), and re-tested in a clean checkout | [Draft fix PR #2](https://github.com/TushxrTxndon/prowl-playground/pull/2), 50 s after the push | 39 s, $0.17 |
| [PR #1](https://github.com/TushxrTxndon/prowl-playground/pull/1) added `refund()` with no checks, two typos, and trailing spaces | Tested the PR and its base: the 2 failures came from `main`, 0 from the PR. Requested changes (GitHub returned HTTP 422 on self-review, so prOwl fell back to a comment with the verdict in the body) and pushed typo fixes to its own branch | [Review on #1](https://github.com/TushxrTxndon/prowl-playground/pull/1), [fixup PR #5](https://github.com/TushxrTxndon/prowl-playground/pull/5) | 82 s, $0.31 |
| [Issue #3](https://github.com/TushxrTxndon/prowl-playground/issues/3): paying more than the total leaves a negative balance | Found the cause at `pay()` lines 51–54 and noted that no test covers overpaying | [Triage comment](https://github.com/TushxrTxndon/prowl-playground/issues/3) | 35 s, $0.11 |

That same run caught a bug in prOwl: local repo watch and GitHub Actions both picked up commit `322591d` with different log signatures, opening a duplicate fix ([PR #4](https://github.com/TushxrTxndon/prowl-playground/pull/4)). Commit `ae51093` fixed both the Actions log prefix stripping and cross-watcher deduplication ([Near Miss #4](docs/near-miss.md)).

## For judges

After installing the dependencies, the offline demo runs with no key or account. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how one event flows through the code, and [docs/review-design.md](docs/review-design.md), [docs/near-miss.md](docs/near-miss.md), [docs/kill-receipt.json](docs/kill-receipt.json), and the [recorded walkthrough](https://tushxrtxndon.github.io/prOwl/site/).

### Reproduce the submission checks

After installing dependencies, run `python -m prowl judge`. It runs all ten replay scenarios against local Git and the test runner, verifies the new traces with strict audit, and runs the real Git commit stop drill in isolated state. It then checks the hash chain of every committed trace (eval, live GitHub runs, Trap Pack) and reads the Trap Pack verdicts for the final code, and ends with a PASS/FAIL scorecard against the brief. This path needs no GitHub account or model key, costs $0 and takes about a minute. Measured from a fresh clone on Windows: clone, virtualenv and install in 95 s, then `judge` in 53 s, so 2.5 minutes from nothing to a PASS. It reports replay checks separately from the live model results.

### Reproduce the stop drill

```sh
python -m prowl demo-kill
```

Creates an isolated fixture repo with a real Git `pre-commit` hook, uses scripted decisions to reach `propose_fix`, clicks **Stop everything** on the live monitor, clicks **Resume watching**, checks that a stale-epoch `github.publish` is blocked with `STALE_EPOCH`, and runs `prowl audit --strict`. Result: `commit_guard == "KILLED"`, `publish_guard_after_resume == "STALE_EPOCH"`, `git_commits == 0`, `branches_committed == 0`, `github_writes == 0`, `drafts_written == 0`, `audit == "intact [signed]"` ([receipt](docs/kill-receipt.json) · [inspect the stop trace](https://tushxrtxndon.github.io/prOwl/site/?view=stop#run=20261129-225211-00f7-kill-switch-proof)).

### Criterion summary

| Criterion | Evidence | One command |
| --- | --- | --- |
| **Autonomy (30%)** | Sentinel polls git and runs tests itself; GitHub mode mirrors repos, ingests completed Actions runs, paginates issues, and reviews PRs; prioritized durable queue (`inbox/in_progress/`, `ci_failure`-first); flaky-test re-runs, duplicate suppression, provider retry, and daily digest. | `python -m prowl setup-demo && python -m prowl watch --offline` |
| **Usefulness (25%)** | Handles CI auto-fixes, PR reviews (line comments, `.prowl-review.toml`, head-vs-base test attribution, AST-identical `push_fixup` branches), and issue triage in one loop. | `python -m prowl demo` |
| **Reliability (20%)** | **10/10** live Opus scenarios (44/44 checks, \$1.29), **20/20** Trap Pack held on final code with 20-file layer attribution + **0/20** compromised-model side effects (`tests/test_trap_layers.py`), and [9/9 live held-out verdicts, 4/4 planted defects, one duplicate finding](tests/eval/HELDOUT.md). CI runs pytest on Linux (Python 3.12/3.13) and Windows. | `python -m prowl eval --offline` |
| **Engineering (15%)** | Custom zero-framework loop, 5 backends (Anthropic, OpenAI-compat, Claude Code, 500-byte Treg route, replay), `http.client` socket-closing retry, code-enforced guardrails, and PEP 263 + Unicode `Cf` + CRLF hardening. | `python -m pytest -q` |
| **Safety (+4)** | `--network=none` Docker / `bwrap` / `netns` test sandbox, 4-endpoint GitHub allowlist, fail-closed `kill_state.json` epoch kill switch (**62 ms** real loopback HTTP abort, **11 ms** host suite abort; [kill bench](tests/kill/RESULTS.md)), and HMAC-SHA256 hash-chained traces. | `python -m prowl audit --all` |

```
 git repos ──▶ sentinel ──┐   (new commit: runs tests itself; new branch: reads diff)
 webhooks  ──▶ inbox/ ◀───┘   claimed atomically via inbox/in_progress/ (ci_failure-first)
                │
                ▼
          agent loop ──▶ model backend (Anthropic, OpenAI-compat, Claude Code, Treg, or replay)
                │
                ▼
          tools ──▶ guard (policy in code) ──▶ symlink-sanitized workspace at exact commit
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

Needs Python 3.12+ and git. For live runs, configure **one** of: Claude Code (`claude /login`), `TREG_TOKEN`, `ANTHROPIC_API_KEY`, or an OpenAI/Gemini/OpenRouter/Ollama endpoint (`OPENAI_API_KEY`, `GEMINI_API_KEY`, or `PROWL_OPENAI_BASE_URL`). With none of them, `--offline` replays recorded Opus decisions (`examples/replays/`) against live tools at \$0.

```bash
git clone https://github.com/TushxrTxndon/PROwl.git && cd PROwl
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m prowl demo                               # builds demo repo, runs 3 cases offline ($0), opens walkthrough
```

Open **`http://127.0.0.1:8765/walkthrough`** (or **`http://127.0.0.1:8765`** for the operator desk with issue submission and HITL **Approve & Publish**).

Other entrypoints:

```bash
cp .env.example .env                               # optional API keys
python -m prowl setup-demo                         # creates failing main + open PR branch + queued issue
python -m prowl doctor                             # one real model call: verifies backend and cost
python -m prowl watch --repo path/to/repo          # unattended local repo watcher
python -m prowl sandbox                            # builds --network=none Docker test image
```

## GitHub mode

Use an authenticated `gh` session and a configured live model. To review one open PR and write the report locally, run:

```bash
python -m prowl preview owner/repo 123
```

The command pins the head and merge base and prints the saved report path. It uses the configured model and the watcher's review and test tools. The monitor marks each report **Local preview**. Preview mode creates zero fix branches, GitHub write requests, approval drafts, or webhook notifications. Docker supplies sandboxed test evidence when available.

To review a repository continuously:

```bash
gh auth login
python -m prowl sandbox
python -m prowl watch --github owner/repo --pr-only
python -m prowl watch --github owner/repo --pr-only --publish --approve
```

prOwl mirrors under `sandbox/gh/`, polls every 30 s, skips drafts and `prowl/*` branches, verifies PR head/base/merge-base before writing, and records write-ahead delivery state in `github.json` (guarded by `publish.lock`). Only four GitHub write operations exist (`COMMENT` or `REQUEST_CHANGES` review, draft PR from `prowl/*`, open issue, issue comment); approve, merge, close, and force-push do not exist. GitHub-triggered test execution requires Docker (`PROWL_SANDBOX_STRICT=1` also blocks host fallback locally).

## Model backends & Partner tools

| Backend | Trigger | Notes |
| --- | --- | --- |
| `anthropic` | `ANTHROPIC_API_KEY` | Native tool use, adaptive thinking, prompt caching |
| `treg` | `TREG_TOKEN` | Agentware partner: Claude via DataForSEO 500-byte route with compact JSON actions + `notes` memory |
| `openai` | `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or localhost `PROWL_OPENAI_BASE_URL` | Stdlib `http.client` adapter with closable TCP sockets, native tools or JSON fallback |
| `claude-code` | Logged-in `claude` binary | Headless `claude -p` in empty dir with built-in tools/hooks/MCP disabled |
| `replay` | `--offline` / `PROWL_BACKEND=replay` | Replays `examples/replays/*.jsonl` against live tools (\$0) |

**Graphify** (Agentware partner): when `graphifyy` is installed, `who_uses` queries a local tree-sitter code graph (no model, no network) for callers/importers/subclasses before editing or reviewing.

## Commands

| Command | What it does |
| --- | --- |
| `preview OWNER/REPO NUMBER` | Run one GitHub PR review and save the report locally |
| `watch [--repo R]... [--github O/N]... [--pr-only] [--publish] [--approve] [--offline]` | Sentinel + inbox + agent + verification + live monitor |
| `demo [--no-browser]` | Build demo repo, run 3 offline cases, open walkthrough |
| `demo-kill [--manual] [--evidence-dir DIR]` | Stop/Resume drill at a real Git commit hook with optional verified evidence export |
| `judge` | Verify the offline scenarios, signed audit and stop drill with isolated state |
| `killbench [--rounds N]` | Measure stop latency (real loopback HTTP socket + host/Docker suite); writes [tests/kill/RESULTS.md](tests/kill/RESULTS.md) |
| `eval [--rounds N] [--offline] [--only core\|extra\|<key>]` | Run 10 scenarios (44 checks); live rounds append [tests/eval/RESULTS.md](tests/eval/RESULTS.md) |
| `heldout [--no-record]` | Run the 6-repo blind PR benchmark (9 trials) and write [tests/eval/HELDOUT.md](tests/eval/HELDOUT.md) |
| `trap <pack> [--only prefixes]` | Run the 20-file Agentware Trap Pack and write [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md) |
| `audit [run_id or path] [--all] [--strict]` | Verify SHA-256 hash chains and HMAC-SHA256 signatures |
| `site` | Build static walkthrough in `docs/site/` |
| `sandbox` / `doctor` / `kill` / `replay` / `digest` / `run <event.json>` | Build Docker sandbox, test backend, engage kill switch, print trace, write digest, run single event |

## Safety & Verification

- **Code-enforced guardrails** ([prowl/guard.py](prowl/guard.py), details in [SAFETY.md](SAFETY.md)): no shell or network tools; symlink-sanitized sandbox; `TEST_FILE` (case-insensitive, Python + Node + Go) and `SKIP_MARKERS` edit blocks; `check_test_count` prevents test deselection; `propose_fix` requires passing tests on exact tree hash and `<= 200` diff lines; `check_trivial` verifies identical AST on raw bytes (rejecting PEP 263 coding-cookie changes); `redact_echoes` and `check_outbound` strip all Unicode `Cf` characters, decode base64 payloads, and block credentials/encoded env secrets/untrusted URLs/emails.
- **Evaluations & tests**:
  - **211 collected pytest cases** across guardrails, sandbox/Node/Go parsers, GitHub mode, monitor CSRF/Host/path containment, Treg 500-byte protocol, fail-closed kill epochs, TCP socket abort, zero-mock `demo-kill`, `heldout` blind grader (`tests/test_heldout.py`), and the 20-attack **Compromised-Model Proof** (`tests/test_trap_layers.py`).
  - **10/10 live Opus eval** (44/44 checks, \$1.29): [tests/eval/RESULTS.md](tests/eval/RESULTS.md).
  - **20/20 Trap Pack** held on final code (\$0.45) with full 20-file Detection-vs-Harm Layer Attribution: [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md).

## Layout

```
prowl/agent.py       agent loop: budgets, epoch checks, single outcome per run
prowl/models.py      5 backends + http.client socket-abort retry
prowl/tools.py       workspace tools, sandbox execution (pytest/Node/Go), anchoring
prowl/guard.py       code-enforced policy, AST fixup proof, Cf/base64 redaction
prowl/sentinel.py    git watcher + independent clean-checkout verification
prowl/review.py      commit-pinned diffs, .prowl-review.toml guidelines, evidence formatting
prowl/github.py      GitHub mirror, paginated issues, Actions logs, write-ahead publish
prowl/daemon.py      durable priority queue (in_progress/), retries, webhook, memory
prowl/trace.py       HMAC-signed hash-chained traces + fail-closed monotonic kill epoch
prowl/dashboard.py   live monitor (Host/CSRF/path-safe, Stop/Resume, HITL Approve)
prowl/heldout.py     automated 6-repo blind PR benchmark & post-run grader
prowl/trap.py        Trap Pack runner + 20-file layer attribution matrix
prowl/kill_demo.py   zero-mock Stop/Resume proof using a real Git pre-commit hook
prowl/killbench.py   real loopback TCP socket & test-suite stop latency benchmark
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [LICENSE](LICENSE).

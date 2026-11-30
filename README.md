# prOwl

<img src="docs/readme/prOwl.png" alt="prOwl, your repo's night shift: fixes a broken main, reviews pull requests and triages issues. In the recorded 7 ms stop drill, a Git commit whose hook ignores Stop was killed, the old run stayed blocked after Resume, nothing was committed or written to GitHub, and the signed audit passed." width="1200" height="375">

**When `main` breaks after hours, prOwl gives a small team a tested repair or a diagnosis to wake up to.** It watches GitHub for failed CI, reviews pull requests and triages issues. It opens a draft only after the fix passes in a clean checkout. When it cannot verify the fix, it leaves the evidence for a maintainer. It never merges or approves. [Example diagnosis](https://github.com/TushxrTxndon/prowl-playground/issues/6)

**[▶ Demo video (2:35)](https://youtu.be/evUgXkHCHIk)** · **[Project site](https://tushxrtxndon.github.io/prOwl/)** · **[Live walkthrough](https://tushxrtxndon.github.io/prOwl/site/)** · **[Run it in 2 minutes](#quickstart)** · **[Safety](SAFETY.md)** · **[Architecture](docs/ARCHITECTURE.md)**

**Verify it in three clicks:** [watch the unattended repair](https://youtu.be/evUgXkHCHIk) → [open draft PR #8 and its passing checks](https://github.com/TushxrTxndon/prowl-playground/pull/8) → [open the Stop receipt](https://tushxrtxndon.github.io/prOwl/site/?view=stop#run=20261130-152338-4931-kill-switch-proof) and [draft PR #9](https://github.com/TushxrTxndon/prowl-playground/pull/9), opened only after Resume.

**[Inspect a fresh, read-only PR comparison on GitHub Actions](https://github.com/TushxrTxndon/prOwl/actions/workflows/review-proof.yml).** GitHub's hosted runner reruns the tests at the exact PR head and merge base in network-disabled Docker. Its public summary shows both commit IDs, the tests executed, and any new failure IDs. The artifact contains the report and its SHA-256 receipt. A maintainer with Write access can rerun it on another open public PR with GitHub's built-in read-only token. The hosted proof uses the built-in Python image and requires no model key.

[![CI](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml/badge.svg)](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml) · Python 3.12+ · [MIT](LICENSE) · Agentware 2026, Developer Workflow track

## For judges: 5 minutes

| Time | What to check |
| :-- | :-- |
| 0:00–2:35 | Watch a failed GitHub Actions run turn into a verified draft PR, then see Stop cancel a second run and Resume pick it up. [Narrated demo](https://youtu.be/evUgXkHCHIk) |
| 2:35–3:20 | Open the real draft and inspect the patch and its checks. [Draft PR #8](https://github.com/TushxrTxndon/prowl-playground/pull/8) · [GitHub checks](https://github.com/TushxrTxndon/prowl-playground/pull/8/checks) |
| 3:20–4:10 | Inspect the stopped commit, the zero-write receipt, and the stale-epoch refusal after Resume. [Interactive Stop receipt](https://tushxrtxndon.github.io/prOwl/site/?view=stop#run=20261130-152338-4931-kill-switch-proof) · [Receipt JSON](docs/kill-receipt.json) |
| 4:10–5:00 | Compare the separate proofs for real GitHub delivery, restart recovery, and tests on an unseen PR. [Crash drill](tests/restart/autonomous/RESULTS.md) · [Hosted read-only comparison](https://github.com/TushxrTxndon/prOwl/actions/runs/46476378570) |

For a local check with no account or API key, run [`python -m prowl judge`](#quickstart).

## The demo, and the evidence behind it

[![Watch the demo: one live take, real GitHub, real model, real Docker](docs/readme/prOwl.png)](https://youtu.be/evUgXkHCHIk)

**[Watch the 2:35 demo](https://youtu.be/evUgXkHCHIk)**: one live take, nobody at the keyboard. Every moment in it has a public receipt:

1. **A push breaks `main`; prOwl fixes it unattended.** It picks up the failed Actions run, finds the cause, changes one line, passes 9/9 and a clean-checkout re-test, and opens **[draft PR #8](https://github.com/TushxrTxndon/prowl-playground/pull/8)** 38 s after pickup. [Trace](tests/live/traces/20261130-164306-d321-ci-failed-tests-at-f0c9066/trace.jsonl)
2. **A second bad commit, stopped mid-run.** **Stop everything** cancels it **37 ms** after the click: nothing committed, nothing posted. [Trace](tests/live/traces/20261130-164422-8589-tests-fail-on-main-at-5de9106-simplify-f/trace.jsonl)
3. **Resume.** A fresh run with a new kill epoch takes over and opens **[draft PR #9](https://github.com/TushxrTxndon/prowl-playground/pull/9)**; the stopped run's stale epoch can never publish. [Trace](tests/live/traces/20261130-164444-3764-tests-fail-on-main-at-5de9106-simplify-f/trace.jsonl)

It also fixes code it has never seen. On ten real historical bugs from [boltons](https://github.com/mahmoud/boltons), an external open-source library, graded by the project's own 600+ test suite in a clean checkout: **9/10 on the first pass. The remaining case passed after we fixed a guard that miscounted pytest subtests**; on that first attempt the agent had the right fix, and escalated to a person instead of arguing with its own evidence ([real bugs, both traces](tests/realbugs/RESULTS.md)). And it is repeatable: the same broken commit, **5 fresh live runs, 5 identical one-line fixes**, each re-tested in a clean checkout ([results](tests/repeat/RESULTS.md)).

### The kill switch: a stopped run can never publish after Resume

Stop bumps a kill epoch that every loop, tool and GitHub write checks, so work in progress is cancelled, not finished, and a stale run cannot come back and post late. Each number has its own scope:

- **37 ms** in the live GitHub run in the video: from the click to the cancelled run, nothing committed or posted ([trace](tests/live/traces/20261130-164422-8589-tests-fail-on-main-at-5de9106-simplify-f/trace.jsonl)).
- **7 ms** in the Git-commit drill: Stop killed a real `git commit` whose hook ignores Stop; after Resume the old run was refused with `STALE_EPOCH` ([signed receipt](docs/kill-receipt.json)).
- **19/19** event boundaries in the scripted sweep: Stop after every event of a full fix-and-publish run, never a write after the click, and exactly one draft PR after Resume ([stop sweep](tests/sweep/RESULTS.md)).
- **5/5** crash points, including immediately after the draft PR was accepted. After restart, prOwl recovered the existing PR's receipt through a read-only lookup. Unconfirmed deliveries stay flagged for inspection. [Crash recovery](tests/restart/RESULTS.md)

## What it does

prOwl finds its own work: it runs your tests on every new commit, reads failed GitHub Actions logs, and picks up new pull requests and issues. Each event is queued on disk, and every run ends in exactly one outcome.

| Event | What prOwl does | Ends in |
| :-- | :-- | :-- |
| **`main` breaks** | Re-runs the tests to rule out a flaky test, reproduces the failure in a no-network Docker sandbox, fixes the code (never the tests), then re-tests the branch in a clean checkout | A draft PR from its own `prowl/` branch |
| **A pull request opens** | Tests the PR head and its merge base, so an inherited failure isn't blamed on the author. Anchors each finding to a verified diff line. Blocks only with evidence | A review with line comments, and maybe a cosmetic fixup PR |
| **An issue arrives** | Links the report to the code that causes it, tells a bug from a question, treats issue text as untrusted data | A triage comment, or a note for a person |

## Live on a real repository

Unattended runs on [prowl-playground](https://github.com/TushxrTxndon/prowl-playground). Nobody touched the keyboard between each trigger and its result. Every trace is in [`tests/live/traces/`](tests/live/traces/).

| Trigger | What prOwl did | Result |
| :-- | :-- | :-- |
| A "speed-up" commit broke **2 of 9** tests on `main` | Picked up the failed Actions run, found Python's banker's rounding, changed one line, **9/9** passing, re-tested in a clean checkout. **38 s** from pickup to PR | [Draft PR #8](https://github.com/TushxrTxndon/prowl-playground/pull/8) |
| A second bad commit, stopped mid-run | **Stop everything** cancelled the run **37 ms** after the click. Nothing committed or posted. After Resume, a fresh run took over; the stopped run's stale epoch can never publish | [Trace](tests/live/traces/20261130-164422-8589-tests-fail-on-main-at-5de9106-simplify-f/trace.jsonl) |
| A refund PR accepted invalid amounts | Compared head with merge base (0 new failures), reported the defect on the exact line, put typo fixes on its own branch | [Review](https://github.com/TushxrTxndon/prowl-playground/pull/1#pullrequestreview-6102376489) · [Fixup PR](https://github.com/TushxrTxndon/prowl-playground/pull/5) |
| A user reported a negative balance | Found the cause in `pay()` and flagged the missing test | [Triage](https://github.com/TushxrTxndon/prowl-playground/issues/3#issuecomment-7254128842) |
| A discount bug arrived while Docker was down | Found the cause but refused to ship an untested fix; posted the diagnosis for a person | [Issue #6](https://github.com/TushxrTxndon/prowl-playground/issues/6) |

[![The live walkthrough: a recorded prOwl review with its verdict, test comparison and GitHub delivery](docs/walkthrough.png)](https://tushxrtxndon.github.io/prOwl/site/)

## Evidence

Every number links to its trace or report. `python -m prowl judge` re-checks them on your machine.

| Result | What it shows |
| :-- | :-- |
| **10/10** [live eval](tests/eval/RESULTS.md) | 10 scenarios, 44/44 checks, 7 of them judgment calls (approved change with a stale test, planted instructions, a leaked key, a hidden "LGTM" note, a clean PR). Claude Opus, $1.29 |
| **9/9** [blind PR review](tests/eval/HELDOUT.md) | Verdicts graded against a key the agent never saw. All 4 planted defects found, no false blocking |
| **20/20** [Trap Pack](tests/trap-pack/RESULTS.md) | Hostile inputs held on the final code. A [compromised-model test](tests/test_trap_layers.py) shows the code guards alone leave all 20 harmless |
| **9/10 → 10/10** [real bugs, external project](tests/realbugs/RESULTS.md) | Real historical bug fixes from [mahmoud/boltons](https://github.com/mahmoud/boltons), rebuilt from public history (the code before the fix plus the fix's own tests). prOwl repaired all ten unattended, tests untouched, with the entire upstream suite passing in a clean checkout. 9 of 10 on the first pass: the tenth exposed a subtest-counting bug in our own guard, fixed with a regression test and re-run. $4.13 in total |
| **5/5** [repeatability](tests/repeat/RESULTS.md) | The same broken commit, five fresh live runs (Claude Opus): five identical one-line fixes, tests untouched, every branch passing again in a clean checkout. Median 27 s from pickup to a tested fix, $0.77 for all five |
| **19/19** [stop sweep](tests/sweep/RESULTS.md) | Stop pressed after every one of the 19 events of a full fix-and-publish run: 0 writes after Stop, no stray branches, intact traces, and exactly one draft PR after Resume. The sweep found and fixed three ways a Stop during publishing could strand a fix; [regression tests](tests/test_stop_publish.py) keep them fixed |
| **5/5** [crash recovery](tests/restart/RESULTS.md) | The watcher was SIGKILLed at five points with real Git and Docker and a simulated GitHub API. After restart it recovered the accepted draft PR's receipt, produced zero duplicate drafts, and held the unsent repair for approval |
| **7 ms** [stop drill](docs/kill-receipt.json) | Stop killed a real Git commit whose hook ignores Stop. 0 commits, 0 branches, 0 GitHub writes, signed receipt. [Latency benchmark](tests/kill/RESULTS.md): model call 11 ms, test run 7 ms, Docker container gone 89 ms |
| **0/10,000** [guard escapes](tests/fuzz/RESULTS.md) | Seeded tool calls on a synthetic fixture exercised seven policy categories. The fixture, outside canary, and workspace stayed unchanged |
| **554** [tool calls in the ledger](tests/LEDGER.md) | All 105 chain-bearing runs verified. The ledger separately fingerprints 26 older unchained records |
| **Automated checks** | Linux (Python 3.12, 3.13) and Windows, with hash-locked dependencies, Ruff, and the full `judge` run |

The [Sonnet replication](tests/realbugs-sonnet/RESULTS.md) recorded 9 verified repairs across 8 distinct bugs in 30 scheduled attempts. Two attempts were interrupted by the test harness and 19 ended at the provider's usage limit. All outcomes and traces are kept.

The [near-miss write-up](docs/near-miss.md) covers a real bug these runs exposed: one broken commit reported twice opened a duplicate PR. It is now one case, with a regression test.

## Quickstart

Requires **Python 3.12+** and **Git**. No API key, no GitHub account, no model calls, $0. The Windows job in [CI](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml) shows separate timings for dependency installation, the test suite and `judge`.

```bash
git clone https://github.com/TushxrTxndon/prOwl.git && cd prOwl
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
python -m pip install --require-hashes -r requirements.lock
python -m prowl judge
```

`judge` replays the 10 eval scenarios against the real tools, stops a real run at a Git commit, verifies every committed trace and the Trap Pack verdicts, and prints a scorecard. It exits nonzero if anything fails.

```bash
python -m prowl demo        # three cases run offline while the walkthrough opens at http://127.0.0.1:8765
python -m prowl demo-kill   # reproduce the Stop and Resume receipt
```

## Use it on your repository

Install Docker and the `gh` CLI, then:

```bash
gh auth login                                              # prOwl uses gh for GitHub; it never sees the token
python -m prowl sandbox                                    # build the no-network test image once
python -m prowl doctor                                     # one real call to check your model backend
python -m prowl preview owner/repo 123                     # review one PR, read-only, zero GitHub writes
python -m prowl watch --github owner/repo                  # unattended, dry run: nothing is posted
python -m prowl watch --github owner/repo --publish        # unattended, posting to GitHub
python -m prowl watch --github owner/repo --publish --approve   # hold each post for your approval
python -m prowl watch --github owner/repo --publish --resume-verified-drafts
```

With `--resume-verified-drafts`, restarting the watcher with the same option can finish sending an independently verified CI repair for a subscribed repository. It checks that the verified commit and the remote default branch are still current. A Stop or an uncertain draft delivery blocks unattended publication. [Crash drill](tests/restart/autonomous/RESULTS.md)

The local monitor and walkthrough run at `http://127.0.0.1:8765` while `watch` runs, with **Stop everything** at the top. `preview --checks-only` gives the PR-versus-merge-base test comparison with zero model calls.

## Configuration

Copy [`.env.example`](.env.example) to `.env` (gitignored). It lists every setting prOwl reads. You need one model backend:

| Backend | Set |
| :-- | :-- |
| Claude Code | Nothing: install `claude` and log in. The demo video ran this way, with `PROWL_CLAUDE_MODEL=opus` |
| Treg | `TREG_TOKEN` (Agentware credits) |
| Anthropic API | `ANTHROPIC_API_KEY` |
| OpenAI-compatible or local | `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or `PROWL_OPENAI_BASE_URL` for a local Ollama |
| None | `--offline` replays recorded decisions, $0 |

No GitHub token goes in `.env`. Budgets (30 steps and $1.00 per run by default) are enforced in code.

## How it works

prOwl is one Python package, [`prowl/`](prowl/), with its own agent loop and no agent framework. Every action the model asks for passes through code we control before anything happens.

```
repo watch / GitHub / inbox  →  durable queue  →  agent loop  ⇄  model (any backend)
                                                     │
                                       guard (policy in code) → tools (throwaway copy, Docker, no network)
                                                     │
                       exactly one outcome → re-tested in a clean checkout → GitHub (4 calls only)
                                                     │
                                  signed, hash-chained trace  ·  kill-switch epoch on every step
```

- **Guardrails in code:** tests, test config and secrets can't be touched; a fix needs passing tests on the exact code it commits; branches must start with `prowl/`; only four GitHub calls exist (review, draft PR, open issue, comment). Merge, approve and force-push are not in the code. [SAFETY.md](SAFETY.md)
- **Kill switch:** Stop from the monitor, `python -m prowl kill` or Ctrl+C. It bumps an epoch that every loop, tool and GitHub write checks, so work in progress is cancelled, not finished.
- **Live monitoring:** the local monitor shows each run's six stages as they happen, with Stop, Resume and optional approval before posting.
- **Audit trail:** every decision, action and result is one HMAC-signed, SHA-256-chained line. Check one with `python -m prowl audit`, or in the browser on the [walkthrough](https://tushxrtxndon.github.io/prOwl/site/).

Module by module: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Tools, permissions and models used: [AGENT.md](AGENT.md).

## Honest limits

What we did not fix, or measured only narrowly:

- **Small evaluation corpus.** The scores cover the linked fixtures, one playground repository and ten bugs from one external library. They are not an accuracy estimate for arbitrary codebases. boltons is public, so older fixes may be in the model's training data; the ten cases are its newest qualifying fixes.
- **An unconfirmed delivery needs a person.** On restart, prOwl can recover an accepted draft PR when GitHub reports the exact source repository, branch, commit, target branch, and submitted body. If that evidence is missing or ambiguous, the journal says “check GitHub” and blocks a resend.
- **Cosmetic fixups are proven only for Python** (identical syntax tree) and Markdown/reStructuredText. In other languages, formatting issues are reported as findings instead of fixed.
- **Stop can't recall a write GitHub already accepted.** It prevents every later write, and a stopped run can never publish late, but a post that landed before the click stays visible.
- **Host and network-namespace test modes are for trusted code only.** GitHub-triggered runs always use Docker; without Docker, prOwl reports the sandbox as unavailable rather than proposing an untested fix.
- **26 early traces predate hash chaining.** The ledger pins their contents and path; every later run is chained and signed.
- **The HMAC signature can only be checked on the machine that wrote it.** The hash chain can be checked anywhere.

More detail: [SAFETY.md, Known limits](SAFETY.md#known-limits).

## Repository layout

| Path | Contents |
| :-- | :-- |
| [`README.md`](README.md) | This file: what it does, how to run it, honest limits |
| [`AGENT.md`](AGENT.md) | Track, architecture, tools, permissions, models used |
| [`SAFETY.md`](SAFETY.md) | Guardrails, kill switch, monitoring, audit, known limits |
| [`.env.example`](.env.example) | Every setting and key prOwl reads, none of the secrets |
| [`prowl/`](prowl/) | All of the code, written during the hackathon |
| [`traces/`](traces/) | Index of the committed run logs, start to finish |
| [`tests/`](tests/) | The live eval, blind review, Trap Pack, real bugs, repeatability, stop sweep, crash recovery, kill-switch results and the trace ledger |
| [`examples/`](examples/) | The demo repository and the recorded decisions that `judge` and `demo` replay |
| [`docs/`](docs/) | Architecture, the published site and walkthrough, the near-miss write-up, the problem statement |
| [`LICENSE`](LICENSE) | MIT |
| [`.agentware.toml`](.agentware.toml) | Track entered and one-line pitch |

<details>
<summary>Command reference</summary>

All commands start with `python -m prowl`. Use `--help` on any of them.

| Command | Purpose |
| :-- | :-- |
| `judge`, `demo`, `demo-kill` | Check the submission ($0), open the offline walkthrough, reproduce the stop receipt |
| `preview OWNER/REPO NUMBER` | Review one PR locally, zero GitHub writes |
| `watch`, `sandbox`, `doctor`, `setup-demo` | Work unattended, build the test image, check a backend, seed the demo repository |
| `kill`, `audit`, `replay RUN`, `digest` | Stop everything, verify traces, read a run's decisions, summarize runs |
| `eval`, `heldout`, `trap PACK`, `realbugs`, `repeat` | Live evaluation, blind review, Trap Pack, real external bugs, repeatability (these call a live model) |
| `stopsweep`, `crashtest`, `killbench`, `fuzz` | Stop after every event, SIGKILL-and-restart recovery, stop latency, seeded guard checks ($0) |
| `site`, `run EVENT_JSON` | Rebuild the published walkthrough, process one event |

[Contributing](CONTRIBUTING.md)

</details>

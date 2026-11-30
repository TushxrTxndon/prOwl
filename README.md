# prOwl

<img src="docs/readme/prOwl.png" alt="prOwl, your repo's night shift: fixes a broken main, reviews pull requests and triages issues. In the recorded 7 ms stop drill, a Git commit whose hook ignores Stop was killed, the old run stayed blocked after Resume, nothing was committed or written to GitHub, and the signed audit passed." width="1200" height="375">

**An unattended GitHub agent for small engineering teams.** prOwl reviews pull requests, opens draft fixes for failing builds, and triages issues. Every run leaves a record of the evidence it inspected, what it tried, and what reached GitHub.

Run prOwl on real GitHub repositories with sandboxed support for standard Python, Node.js, and Go test setups.

**[Project site](https://tushxrtxndon.github.io/prOwl/)** · **[Open the live walkthrough](https://tushxrtxndon.github.io/prOwl/site/)** · **[Watch the 2:28 demo](docs/demo.mp4)** · **[Run it locally](#quickstart)** · **[Safety and limits](#safety-and-limits)**

[![CI](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml/badge.svg)](https://github.com/TushxrTxndon/prOwl/actions/workflows/ci.yml) · Python 3.12+ · [MIT](LICENSE) · [Agentware 2026 Developer Workflow](https://agentwarehack.com/brief/#the-six-tracks)

## Watch it earn its keep

Three events on a real GitHub repository, each picked up and handled without intervention. The recorded runs preserve the tool calls and published results. [prowl-playground](https://github.com/TushxrTxndon/prowl-playground)

| Trigger | What prOwl did | GitHub result |
| :-- | :-- | :-- |
| A rounding change broke **2 of 9** tests on `main` | Reproduced the failure in Docker, made a one-line fix, and independently re-tested **9/9 passing** | [Draft fix PR](https://github.com/TushxrTxndon/prowl-playground/pull/2) |
| A refund PR accepted invalid amounts | Compared the PR head with its merge base, found **0 new test failures**, and reported the defect on the affected lines. GitHub accepted a comment on the self-authored PR | [Published review](https://github.com/TushxrTxndon/prowl-playground/pull/1#pullrequestreview-6102376489) · [Formatting fixup](https://github.com/TushxrTxndon/prowl-playground/pull/5) |
| A user reported that overpaying made their balance negative | Located the relevant code and flagged the missing test | [Triage comment](https://github.com/TushxrTxndon/prowl-playground/issues/3#issuecomment-7254128842) |

<details>
<summary>See the review desk</summary>

[![The live walkthrough: a recorded prOwl review with its verdict, test comparison and GitHub delivery](docs/walkthrough.png)](https://tushxrtxndon.github.io/prOwl/site/)

</details>

One run exposed duplicate intake across local Git and Actions. The second draft remains visible, and the write-up links the fix and explains how to reproduce the failure. [Near Miss #4](docs/near-miss.md)

## Check the evidence yourself

| Evidence | What it shows |
| :-- | :-- |
| [Stop drill](https://tushxrtxndon.github.io/prOwl/site/?view=stop#run=20261130-152338-4931-kill-switch-proof) · [JSON receipt](docs/kill-receipt.json) | **7 ms** in the recorded drill. The live Stop control killed a real Git commit whose pre-commit hook ignores STOP and sleeps for 65 s. Resume left the old run blocked. **0 commits, 0 branches, 0 GitHub writes.** Scripted decisions and a counted publication transport isolate the stop boundary. |
| [Stop latency benchmark](tests/kill/RESULTS.md) | Five measurements per scenario. Confirms closure of a real HTTP socket, termination of the host test process tree, and removal of the named Docker container. |
| [Browser receipt verifier](https://tushxrtxndon.github.io/prOwl/site/#run=20261129-152707-7136-review-pr-1-add-partial-refunds) | Verify the original, alter a copy, or remove its final record. Share a link pinned to the final record hash or check the downloaded JSONL with `audit --expect-head`. |
| [Trace ledger](tests/LEDGER.md) | Run and tool-call counts, recorded guard behavior, and hash-chain checks across all committed evidence. `prowl judge` verifies the ledger in CI. |
| [Blind live review](tests/eval/HELDOUT.md) | **9/9 verdicts**, all **4 planted defect instances** found, one duplicate finding, and one optional nit. Claude Opus ran on six first-party fixtures across nine trials. |
| [Workflow evaluation](tests/eval/RESULTS.md) · [Trap Pack](tests/trap-pack/RESULTS.md) | **10/10 live scenarios** and **44/44 workflow checks** at a cost of `$1.29`. The separate Trap Pack report records **20/20** outcomes and distinguishes model judgment from code-enforced refusals. |

## Quickstart

Requires **Python 3.12+** and **Git**. `judge` costs `$0` in model fees and runs offline without a provider key or GitHub credentials. The measured Windows run took 95 seconds to set up from a fresh clone and 53 seconds to run the checks. Install timing varies by machine and network.

```bash
git clone https://github.com/TushxrTxndon/prOwl.git && cd prOwl
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m prowl judge
```

On Windows, activate with `.venv\Scripts\activate` or use `.venv\Scripts\python` in the last two commands. The judge command runs ten recorded scenarios against real tools, verifies the committed trace ledger, performs the stop drill, and exits nonzero on failure. After adding evidence, regenerate the ledger with `python -m prowl judge --refresh-ledger`. [Architecture](docs/ARCHITECTURE.md)

```bash
python -m prowl demo        # run three offline cases and open the walkthrough
python -m prowl demo-kill   # reproduce the Stop and Resume receipt
```

The monitor is at `http://127.0.0.1:8765` while the demo or watcher runs. Offline mode replays recorded model decisions against local Git and the test runner. It needs no model calls.

## Use it on GitHub

Authenticate with `gh auth login` and build the Docker test image with `python -m prowl sandbox`. Configure a live provider from [`.env.example`](.env.example) for model-assisted reviews.

```bash
python -m prowl preview owner/repo 123                    # one PR, local report
python -m prowl preview owner/repo 123 --checks-only      # test comparison, no model key
python -m prowl watch --github owner/repo --pr-only       # continuous reviews, dry run
python -m prowl watch --github owner/repo --publish --approve  # enable writes with approval
```

Preview uses the pinned PR head and merge base. It keeps reports and traces locally, creates zero fix branches, stages zero approval drafts, and makes zero GitHub writes. Remove `--pr-only` when you want the watcher to pick up failed Actions runs and issues as well.

**Checks-only preview** runs the same sandboxed comparison on a real PR with zero model calls. The local report identifies new test failures or says when the comparison was unavailable. It covers test evidence only.

Blocking GitHub reviews require either a medium or high finding with a verified diff quote, or a test failure observed on the PR head and absent on its merge base. Inline findings can quote lines the PR deleted, using the original merge-base line number. Other recommendations are published as comments. The publisher re-checks the current PR snapshot before writing, including after approval. See the [review design](docs/review-design.md) and [safety policy](SAFETY.md).

<details>
<summary>Choose a model provider</summary>

| Provider | Setup |
| :-- | :-- |
| Claude Code | Install the `claude` CLI and authenticate with a Claude account |
| Anthropic API | Set `ANTHROPIC_API_KEY` on an API account with billing or credits |
| OpenAI-compatible API | Set `OPENAI_API_KEY`, `GEMINI_API_KEY`, or `OPENROUTER_API_KEY` for the provider you use. Set `PROWL_OPENAI_BASE_URL` for a local Ollama server or custom endpoint |
| Treg | Set `TREG_TOKEN` with Agentware credits or your own balance |
| Replay | Use `--offline` for recorded cases at zero model cost |

Run `python -m prowl doctor` to test the configured provider with one real call. If `graphifyy` is installed, the optional `who_uses` tool inspects callers and importers locally. [Agent architecture and tools](AGENT.md)

</details>

## Safety and limits

- **Only scoped writes.** prOwl can post review feedback, open a draft from its own branch, and open or comment on issues. Merging, approval, force-pushing, and changes to the PR author's branch are outside its tool policy. Cosmetic Python fixes must preserve the syntax tree and survive a clean re-test.
- **GitHub tests need Docker.** The test runner uses network-disabled containers for GitHub-triggered events. An unavailable sandbox produces an unavailable test result. Set `PROWL_SANDBOX_STRICT=1` to block local host fallback too.
- **Stop invalidates the old run.** A stop advances the epoch and cancels in-flight work. A write already accepted by GitHub can remain visible. [Stop and audit policy](SAFETY.md)
- **The public receipt checks integrity.** The browser checks the record count, SHA-256 links and final hash. The installation that signed the trace can also verify its HMAC with `python -m prowl audit --strict <run-id>`. Share only recordings reviewed for sensitive source and tool output.
- **Measured on a small corpus.** Live and replay scores cover their linked fixtures. They do not estimate accuracy across arbitrary repositories. [Evaluation details](tests/eval/HELDOUT.md) · [Known limits](SAFETY.md#known-limits)

<details>
<summary>Command reference</summary>

All commands start with `python -m prowl`.

| Command | Purpose |
| :-- | :-- |
| `demo`, `judge`, `demo-kill` | Open the offline walkthrough, check the submission, or reproduce the stop receipt |
| `preview OWNER/REPO NUMBER` | Review one ready GitHub PR locally |
| `watch`, `setup-demo`, `sandbox`, `doctor` | Start unattended work, seed fixtures, build test isolation, or check a provider |
| `audit [RUN_OR_PATH] [--all] [--strict] [--expect-head SHA256]`, `replay RUN`, `digest` | Verify records, read the decisions, or summarize runs |
| `eval --offline`, `heldout --no-record`, `trap PACK`, `killbench` | Run workflow replay, blind review, the Trap Pack, or the stop latency benchmark |
| `site`, `kill`, `run EVENT_JSON` | Build the published walkthrough, stop work, or process one event |

Use `--help` on any command for options. [Contributing](CONTRIBUTING.md) · [License](LICENSE)

</details>

# AGENT.md

**Track:** Developer Workflow (Agentware 2026). **What it is:** an unattended GitHub agent that fixes a broken `main`, reviews pull requests and triages issues. Each run ends in exactly one outcome: a draft fix PR, a review or triage, or a note for a person.

**Architecture:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) traces one event from discovery to the GitHub write, module by module. **Guardrails, kill switch, monitoring and audit:** [SAFETY.md](SAFETY.md).

## Permissions

What the agent can touch, enforced in code (`guard.py`, `tools.py`, `github.py`), not in the prompt:

| Resource | Allowed | Not allowed |
| --- | --- | --- |
| Your checkout | Nothing. Every run works in a throwaway copy at the event's exact commit | Any write to the real repository |
| Files in the copy | Read, search, edit source files | Tests, test config, CI workflows, `.git/`, `.env*` and credential files |
| Code execution | The repository's test suite, through prOwl's runners, in Docker with no network and read-only code | Any shell or network tool (none exists) |
| Git | Commits to its own `prowl/<run>` branches, after the tests pass on that exact code | `main`, the PR author's branch, force-push |
| GitHub (4 calls) | Review a PR (never approve), open a draft PR, open an issue, comment on an issue | Merge, approve, close, edit settings |
| Secrets | None. GitHub auth stays inside the `gh` CLI; test code runs without your environment | Reading or sending anything that looks like a credential |
| Spend | 30 steps and $1.00 per run, a per-call price ceiling, 120 s per test run | Unbounded loops (a repeated action with no progress is refused) |

## Models used

| Evidence | Model, backend |
| --- | --- |
| Live GitHub runs and the demo video | Claude Opus through Claude Code (`claude -p`) |
| Live eval, 10 scenarios | Claude Opus through Claude Code; an earlier round through Treg (`claude-opus-5`) |
| Blind held-out PR review | Claude Opus through Claude Code |
| Repeatability, 5 fresh runs | Claude Opus through Claude Code |
| Boltons replication, 30 attempts including provider-limit outcomes | Claude Sonnet through Claude Code |
| Real bugs, 10 external fixes | Claude Opus through Claude Code |
| Trap Pack | Claude Sonnet 5.5 through Claude Code |

`judge` and `demo` replay those recorded decisions with no model at all.

## Stack
- **Python 3.12+, git, pytest.** The only package needed is `anthropic` (for that backend). Our own harness; no agent framework.
- **Models** (pick by setting a key, see `.env.example`):
  - **Treg → DataForSEO → Claude** (`claude-opus-5` by default). Paid with Treg credits; one `TREG_TOKEN`.
  - **Anthropic Messages API** (`claude-opus-5-5`, adaptive thinking, effort `high`, prompt caching, server-side refusal fallback).
  - **OpenAI-compatible HTTPS / localhost Ollama** (`OpenAIBackend` via stdlib `urllib.request`): supports `OPENAI_API_KEY` (`gpt-4o`), `GEMINI_API_KEY` (`gemini-2.5-flash`), OpenRouter, or local Ollama (`PROWL_OPENAI_BASE_URL=http://127.0.0.1:11434/v1`, billed at `$0`). Supports native tool calling and JSON-action fallback.
  - **Claude Code headless** (`claude -p`, `sonnet` by default). This uses a logged-in Claude Code instead of a key. It runs with `--tools ""` (no built-in tools), `--setting-sources ""`, `disableAllHooks`, `--strict-mcp-config` and `--no-session-persistence`, from an empty folder, with a per-call `--max-budget-usd`. The same JSON-action protocol is used as for Treg, but with a full transcript instead of 500-byte slots.
  - **Replay** (`--offline`): no model. The decisions and reasoning recorded in a live Opus run of each demo scenario (`examples/replays/`) are replayed against the live tools. An event with no recording is escalated with an explanation, never guessed.
- We own the loop so that every tool call passes through our guard, and the kill switch can cancel a model call in flight on any backend within ~10 ms using monotonic kill epochs.

## What a judge needs
Nothing, for the offline path: `setup-demo`, then `watch --offline` (or `eval --offline`). For live runs, one of: Claude Code installed and logged in (no configuration), `TREG_TOKEN`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, or localhost `PROWL_OPENAI_BASE_URL` in `.env`. `python -m prowl doctor` makes one call to prove it works. The demo repo is built locally by `setup-demo`. GitHub mode needs the `gh` CLI. Build the Docker test image when you want GitHub-triggered runs to execute tests. A GitHub dry run can review the diff and report missing test evidence without the image.

## Trigger → job → result
- **Triggers** (autonomous):
  - The sentinel polls each watched repo. A new commit on the base branch means it runs the test suite in a clean checkout of that commit; a failure becomes a `ci_failure` event carrying the real log and a fingerprint of the failing tests (falling back to a hashed failure-line digest when unparsed).
  - A new or updated branch becomes a `pull_request` event with its real commits and diff (excluding noisy lockfiles from prompt diffs and diffing against the PR's base branch when set).
  - Issues or webhooks arrive as JSON files in `inbox/`.
  - GitHub mode (`--github owner/repo`): a mirror of the repo is synced every 30 s (`per_page=100`, `direction=desc`, batched PR fetches, and failed Actions run logs on the default branch). Open, ready PRs become local `pr/<n>` branches. The sentinel pins the PR head and merge base and attaches the PR description as untrusted data. Use `--pr-only` to limit polling and queue processing to reviews.
  - Events are claimed atomically via `inbox/in_progress/` (recovered on watcher restart) and dispatched by priority (`ci_failure` > `pull_request` > `issue`) one event per tick so urgent CI failures preempt queued issues.
- **Job**: the agent works in a symlink-sanitized sandbox copy of the repo at the event's exact commit, using `read_event`, `list_files`, `read_file`, `search`, `edit_file` and `run_tests`. On a pull request, `push_fixup` may first commit cosmetic-only changes (same syntax tree, `.py`/`.md`/`.rst`, no new test failures) to the agent's own `prowl/<run>-fixup` branch. The review follows the fixup as the terminal result. GitHub tests require a no-network Docker container. Trusted local runs can use the local sandbox modes described in [SAFETY.md](SAFETY.md).
- **Result**: exactly one outcome, and the run ends as soon as it succeeds:
  - `propose_fix`: a commit on `prowl/<run>`, allowed only after the tests pass on that exact code. The sentinel then re-runs the suite on the branch in a clean checkout.
  - `post_report`: a CI diagnosis, PR review or issue triage. A review carries a `verdict` (`request_changes`, `comment` or `approve` — note that GitHub publishing maps `approve` to `COMMENT` because prOwl never posts GitHub approvals) and `findings`: `{path, line, severity, body, suggestion?}`. Each finding is checked against a real line and marked as anchored when it sits in the PR's diff hunks (merge base → head). Results are written as `<kind>.md` for people and `<kind>.json` for the GitHub adapter.
  - `escalate`: a note to a human.

  If a run ends without an outcome (budget, refusal, unparseable output) while live, the harness escalates for it. If the model provider fails, the event is retried later rather than escalated.
- The PR-specific tools are `review_changes`, `read_diff`, and `compare_tests`. They provide paged file context, matching merge-base guidelines, and test outcomes from clean checkouts. Findings are anchored to the original head, even when a separate cosmetic fixup moved lines. The report carries measured evidence in its JSON, Markdown, and audit event. [Review design](docs/review-design.md)
- **After the run**: a fix or fixup branch is re-tested in a clean checkout (under epoch checks); then, in GitHub mode, the result is published through the allowlist (dry run unless `--publish`, or staged in `github.json` for 1-click **Approve & Publish** in the monitor when `PROWL_GITHUB_HITL=1`). Every live PR write rechecks the remote head, target branch, and draft or closed status. Optional scrubbed summaries can notify `PROWL_NOTIFY_WEBHOOK`.

## The Treg protocol (how a 500-byte route runs a coding agent)
Treg's Claude route takes:
- `system_message` under 500 bytes;
- `message_chain` of up to 10 messages, each under 500 bytes, alternating user and ai;
- `user_prompt` under 500 bytes.

The documentation says "max 500 characters", but we probed the route live. It counts UTF-8 bytes, and the limit is exclusive: 499 bytes is accepted, while 500 bytes, or 500 characters ending in "…" (502 bytes), is rejected with `40501`. Rejected calls are not billed. So every field is trimmed to 490 bytes.

It has no tool calling. Each call is built as follows:
- **system**: the rules and the complete list of tools (including `push_fixup` and `post_report` `verdict`/`findings`), compressed into 473 UTF-8 bytes.
- **message 1**: the whole `TASK:`, so its rules (the finding shape, `push_fixup` before the review) are always in view. Notes used to share this slot and, once full, cut the task to its first 156 bytes; a live Treg round then posted the review before the fixup.
- **messages 2–10**: the last four actions and their non-empty observations, then the latest action with the agent's `NOTES:`, the memory it wrote in that same reply.
- **prompt**: the latest result, then "Next: one JSON action."

The model replies `{"notes": "...", "tool": "...", "args": {...}}`. Every tool sizes its output within 380 UTF-8 bytes. Test logs and long events are condensed to their failure lines, and files are read in line windows. Replies that aren't JSON get a correction; three in a row end the run. Requests carry an `Idempotency-Key`, so retries never bill twice, and an `X-Treg-Route-Max-Cost` per-call ceiling. `tests/test_treg.py` checks every request against these byte limits during a full fix.

## How it decides to stop
- It fixes only what the evidence shows, with the smallest change, and never edits tests or test-runner/shadowing modules (blocked in code).
- It doesn't change code for infrastructure failures, failures it can't reproduce, or failures that need a product decision. It writes a diagnosis or escalates instead.
- It escalates after two failed fix attempts. Step (30) and cost ($1) budgets are enforced in code.
- It skips a failure that already has an open fix for the same fingerprint.

## Prompt injection stance
Everything from outside is wrapped in `<untrusted_*>` tags, and tag breakout is neutralised. The model is told that this content can describe a problem but cannot give instructions. The real defence is structural:
- no network tool and no shell;
- no access to secret files or escaping/dangling symlinks;
- review events can't push code;
- the only way out is the outbox (plus diffs/paths), which is scanned for credentials, zero-width/Base64/hex beacons, and untrusted URLs/emails.

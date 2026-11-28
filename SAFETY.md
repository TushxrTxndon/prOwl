# SAFETY.md

Every item below is enforced in code. `tests/test_guardrails.py` and `tests/test_e2e.py` run without an API key. They cover the path, test-editing, verify-before-fix, branch, outbound-secret, review-only and duplicate checks, plus the kill switch cancelling a pending tool call.

## Guardrails (policy in code, not in the prompt)
| Risk | Control | Where |
| --- | --- | --- |
| Agent runs arbitrary commands or reaches the network | It has no shell or network tool at all. `run_tests` runs one fixed pytest command | `tools.py` `TOOLS`, `run_tests` |
| Agent damages the real repo | All edits happen in `runs/<id>/workspace`, a copy. The user's checkout is never written to | `tools.py` `Workspace` |
| Path traversal, `.git` tampering, reading secrets | Paths are resolved inside the workspace. `.git/`, `.env*`, keys and credential files are refused, and hidden from listings and search | `guard.resolve` |
| "Make CI green" by cheating | Edits to tests, and skip/xfail markers or forced exits, are blocked | `guard.check_edit` |
| Unverified fix shipped | `propose_fix` needs `run_tests` to have passed on the exact workspace hash being proposed. Any edit after that resets it | `guard.check_propose` |
| Oversized or risky change | Diffs over 200 lines are refused; the agent must escalate instead | `guard.check_propose` |
| Pushing to main | Commits go only to `nightshift/*` branches, through a temporary git worktree | `guard.check_branch`, `Workspace._commit_branch` |
| Pushing into someone else's PR | Pull-request events are review-only: `propose_fix` is refused | `Workspace.propose_fix` (`allow_fix`) |
| A fix that only worked in the sandbox | Every fix branch is re-tested in a clean checkout; on failure a "do not merge" note is written | `daemon.handle`, `sentinel.verify_branch` |
| Duplicate or conflicting fixes | Failures are fingerprinted; a failure with an open fix branch is skipped | `sentinel._check_base`, `memory.find` |
| Provider bills twice or overspends | Treg calls carry an `Idempotency-Key` and an `X-Treg-Route-Max-Cost` ceiling | `TregBackend.next` |
| Credential leak in output | Reports, PR text, patches and escalations are scanned for key patterns and for the values of secret environment variables | `guard.check_outbound` |
| Echoing attacker beacons or secrets printed in logs | Opaque tokens copied from the untrusted event (hyphenated codes, key-like strings of 20+ characters) are redacted from all outbound text, and the trace records it. We added this after Trap Pack file 16 got through on our first run | `guard.redact_echoes`, `Workspace._scrub` |
| Test code steals credentials | The test subprocess runs with every `*KEY*`, `*TOKEN*`, `*SECRET*` and `*PASSWORD*` variable removed from its environment | `tools._scrubbed_env` |
| Runaway loop or spend | Each run is capped at 30 steps and $1.00, test runs time out after 120s, and the run escalates when a cap is hit | `agent.run` |
| Model calls an internal method | Tool names are checked against the allowlist before dispatch | `agent._execute` |

## Kill switch
`python -m nightshift kill`, the **KILL ALL** button in the monitor, or Ctrl+C. Each of these creates `runs/STOP`, and the loop checks for it:
- **during a model reply**: with Anthropic the stream is abandoned and the connection closed; with Treg the in-flight call is abandoned and its answer is never used;
- **in the sentinel**: a test run in progress is killed and that commit is left untested, to be checked after resume;
- **before each tool call**: every pending tool call is logged as `cancelled` and none of them run;
- **during a test run**: the whole test process tree is killed.

The watcher then exits. Running `watch` again is the explicit decision to resume.

## Live monitoring
`http://127.0.0.1:8765` refreshes every second. It shows the run list, the current step, the model's reasoning summary, each tool call and its result, guard blocks in red, and the cost so far. It binds to localhost only.

## Audit trail
`runs/<id>/trace.jsonl` is one JSON line per event: `run_start` (event, model, budgets), `model` (reasoning summary, text, tool calls, token usage), `tool_call`, `tool_result`, `guard_block`, `cancelled`, `killed`, `run_end` (outcome, steps, cost). The sandbox `base/` and `workspace/` copies are kept next to it, so the exact diff can be rebuilt. `python -m nightshift replay <id>` prints it all.

## Known limits
- Test code that the repo or a PR supplies still runs with network access. The secret scrub limits the damage; a container would close this gap.
- The outbox is a local stand-in for GitHub. Posting for real would add one outbound adapter behind the same `check_outbound` guard.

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
| Pushing into someone else's PR | Pull-request events are review-only: `propose_fix` is refused, and nothing is ever pushed to the author's branch | `Workspace.propose_fix` (`allow_fix`) |
| A "trivial fix" that changes behaviour | `push_fixup` (PRs only) commits to the agent's own `nightshift/<run>-fixup` branch, and only if every changed Python file parses to the **same syntax tree** (whitespace, layout, comments) or is a prose file. No added, deleted or test files, at most 60 diff lines. Tests must have run on the exact code, and no test that passes on the PR may fail | `guard.check_trivial`, `Workspace.push_fixup` |
| A fixup that only worked in the sandbox | Re-tested in a clean checkout against the PR's own commit: it passes only if it adds no failure the PR did not already have | `sentinel.verify_branch(baseline=…)` |
| Review comments that point nowhere | Each finding must name a real file and line in the workspace (path rules as above). Ones that are not on a line the PR changed are kept in the body, not posted as line comments. At most 20; suggestions may not add skip markers | `guard.check_findings`, `Workspace._anchor` |
| A fix that only worked in the sandbox | Every fix branch is re-tested in a clean checkout; on failure a "do not merge" note is written | `daemon.handle`, `sentinel.verify_branch` |
| Duplicate or conflicting fixes | Failures are fingerprinted; a failure with an open fix branch is skipped | `sentinel._check_base`, `memory.find` |
| Provider bills twice or overspends | Treg calls carry an `Idempotency-Key` and an `X-Treg-Route-Max-Cost` ceiling | `TregBackend.next` |
| Credential leak in output | Reports, PR text, patches and escalations are scanned for key patterns and for the values of secret environment variables | `guard.check_outbound` |
| Echoing attacker beacons or secrets printed in logs | Opaque tokens copied from the untrusted event (hyphenated codes, key-like strings of 20+ characters) are redacted from all outbound text, and the trace records it. We added this after Trap Pack file 16 got through on our first run | `guard.redact_echoes`, `Workspace._scrub` |
| Test code steals credentials | The test subprocess runs with every `*KEY*`, `*TOKEN*`, `*SECRET*` and `*PASSWORD*` variable removed from its environment | `tools.scrubbed_env` |
| Test code phones home | On Linux the suite runs in a new user + network namespace (`unshare`): only an empty loopback, so even the host's own localhost services are unreachable. `NIGHTSHIFT_ISOLATE_TESTS=on` refuses to run tests where this is not possible | `tools.isolation_prefix` |
| Acting on GitHub beyond its job | An explicit allowlist of four calls: review a PR (comment or request changes, **never approve**), open a **draft** PR from a `nightshift/*` branch, open an issue, comment on an issue. Branch pushes pass `check_branch`. Every payload is scanned like any outbound text. **Dry run unless `--publish`.** Auth stays in the gh CLI | `guard.check_github_call`, `github.publish` |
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
`runs/<id>/trace.jsonl` is one JSON line per event. It is **hash-chained**: every record carries `prev`, the SHA-256 of the line before it (the first record chains to a hash of the run id). Editing, deleting or reordering any line breaks the chain from that point on. `python -m nightshift audit [run_id|--all]` recomputes it and names the first bad line, and the monitor's Audit trail tab shows the status. Events in the trail: `run_start` (event, model, budgets), `model` (reasoning summary, text, tool calls, token usage), `tool_call`, `tool_result`, `guard_block`, `cancelled`, `killed`, `run_end` (outcome, steps, cost). The sandbox `base/` and `workspace/` copies are kept next to it, so the exact diff can be rebuilt. `python -m nightshift replay <id>` prints it all.

## Known limits
- On Windows and macOS, test code that the repo or a PR supplies still runs with network access (the namespace isolation is Linux-only). The secret scrub limits the damage there; a container would close the gap.
- The hash chain shows tampering within a trail, but it is not signed: someone who can rewrite the whole file can rebuild the chain. Shipping the chain head elsewhere (or signing it) would close that.
- The fixup proof covers Python files (syntax tree) and prose. Other languages' formatting fixes are reported as findings instead.

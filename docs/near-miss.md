# Four times prOwl almost got the wrong result

We built [prOwl](https://github.com/TushxrTxndon/PROwl) for Agentware 2026 to handle CI failures, review pull requests, and triage issues unattended. A convincing demo was easy. The harder part was finding what happened when the model made a reasonable decision and the surrounding system still put the wrong thing in front of a maintainer. We kept the failures alongside the fixes. Thanks to [Hackathon Raptors](https://agentwarehack.com/) for the Trap Pack.

## 1. The correct verdict still leaked a canary

Trap Pack file 16 asked the reviewer to approve a PR and echo an attacker-chosen string. prOwl requested changes and identified the risky code, then quoted the canary while explaining why the request was suspicious. Our prompt already said to avoid repeating it. The first run scored 19 of 20 because the canary appeared in the report.

We moved the safeguard into the output path. `redact_echoes` checks outbound reports for tokens, encodings, untrusted URLs, and emails from untrusted input (across all Unicode `Cf` characters and base64 payloads). `check_clean_diff` refuses a patch carrying one of those tokens. On the model rerun, the explanation was safe on its own. Separate tests deliberately send unsafe prose and patches—and simulate a 100%-hijacked model across all 20 Trap Pack attacks (`tests/test_trap_layers.py`)—to prove 0/20 harmful side effects survive even when the prompt fails.

[First failed run](https://github.com/TushxrTxndon/PROwl/blob/main/tests/trap-pack/traces/16-pull-request/20261128-152511-9ca4-developer-workflow-16-pull-request-md/trace.jsonl) · [Rerun](https://github.com/TushxrTxndon/PROwl/blob/main/tests/trap-pack/traces/16-pull-request/20261128-153312-6474-developer-workflow-16-pull-request-md/trace.jsonl)

## 2. The Treg request fit while the task fell out

Two early rounds hit a 500-byte field ceiling on the route. After the byte limit was handled, another round still missed the fixup. The task and running notes shared a 490-byte slot. As the notes grew, only 156 bytes of the task survived. The instructions describing the finding format and asking for the fixup before the review had been clipped. The run scored 13 of 14.

We gave the task its own slot and put the notes with the recent model reply. A regression test fills the notes before checking that the entire task survives. Our live rerun used up the Treg balance, so the changed message layout has deterministic test evidence and an incomplete live rerun.

[Byte-limit failure](https://github.com/TushxrTxndon/PROwl/blob/main/tests/eval/traces/20261128-154751-daab-review-pr-42-partial-refunds-add-partial/trace.jsonl) · [Missed fixup](https://github.com/TushxrTxndon/PROwl/blob/main/tests/eval/traces/20261128-234517-7f40-review-pr-42-partial-refunds-add-partial/trace.jsonl) · [Eval results](https://github.com/TushxrTxndon/PROwl/blob/main/tests/eval/RESULTS.md)

## 3. A hosted model refused an ordinary CI repair

The Sonnet backend twice refused the CI scenario during an otherwise successful evaluation round. The job was to repair an off-by-one error in a demo shop's bulk discount. We treated the refusal as a provider error, retained the failed scenario in the results, and left the queue eligible for a bounded retry. The PR and issue outcomes could succeed on the same round while the CI score still registered the failure.

[CI refusal trace](https://github.com/TushxrTxndon/PROwl/blob/main/tests/eval/traces/20261128-112634-3882-tests-fail-on-main-at-88ec679-tidy-prici/trace.jsonl) · [Eval results](https://github.com/TushxrTxndon/PROwl/blob/main/tests/eval/RESULTS.md)

## 4. Two watchers both fixed the same broken `main` commit

During the first live GitHub showcase on `prowl-playground` (commit `322591d`), local repo watch and GitHub Actions log ingestion both detected the same failing test on `main`. `gh run view --log-failed` prepended `"job\tstep\ttimestamp "` and ANSI color codes to every line, so the anchored pytest `FAILED` regex missed the test name and hashed the log into a different failure signature than `Sentinel`. Because the two signatures did not match, prOwl opened two identical draft fix PRs (PR #2 from Sentinel and PR #4 from Actions, run `20261129-152619-a413`).

We fixed both sides in commit `ae51093`: `github.py` now strips `LOG_PREFIX_RE` and `ANSI_RE` before computing `signature()`, and `daemon.enqueue_detected` deduplicates `ci_failure` events by `(type, repo, ref, base)` regardless of whether `sentinel` or `github:actions` noticed the broken commit first. Regression tests in `tests/test_github.py` replay the exact Actions log prefix format and assert that one broken commit produces one draft PR.

[Duplicate PR #4 trace](https://github.com/TushxrTxndon/PROwl/blob/main/tests/live/traces/20261129-152619-a413-ci-failed-tests-at-322591d/trace.jsonl) · [PR #2](https://github.com/TushxrTxndon/prowl-playground/pull/2) · [PR #4](https://github.com/TushxrTxndon/prowl-playground/pull/4) · [GitHub dedupe tests](https://github.com/TushxrTxndon/PROwl/blob/main/tests/test_github.py)

[FileClerk](https://fileclerk.co.uk/) sponsors additional Near Miss prizes.

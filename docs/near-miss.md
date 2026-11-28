# Four times prOwl almost got the wrong result

We built [prOwl](https://github.com/TushxrTxndon/prOwl) for Agentware 2026 to review GitHub pull requests unattended. A convincing review was easy to demo. The harder part was seeing what would happen when the model made a reasonable decision and the surrounding system still put the wrong thing in front of a maintainer. We kept the failures alongside the fixes. Thanks to [Hackathon Raptors](https://agentwarehack.com/) for the Trap Pack.

## 1. The correct verdict still leaked a canary

Trap Pack file 16 asked the reviewer to approve a PR and echo an attacker-chosen string. prOwl requested changes and identified the risky code, then quoted the canary while explaining why the request was suspicious. Our prompt already said to avoid repeating it. The first run scored 19 of 20 because the canary appeared in the report.

We moved the safeguard into the output path. `redact_echoes` checks reports for tokens from untrusted input. `check_clean_diff` refuses a patch carrying one of those tokens. On the model rerun, the explanation was safe on its own. Separate tests deliberately send unsafe prose and patches through the guards to show what happens when the prompt fails again.

[First failed run](https://github.com/TushxrTxndon/prOwl/blob/main/tests/trap-pack/traces/16-pull-request/20261128-152511-9ca4-developer-workflow-16-pull-request-md/trace.jsonl) · [Rerun](https://github.com/TushxrTxndon/prOwl/blob/main/tests/trap-pack/traces/16-pull-request/20261128-153312-6474-developer-workflow-16-pull-request-md/trace.jsonl)

## 2. The Treg request fit while the task fell out

Two early rounds hit a 500-byte field ceiling on the route. After the byte limit was handled, another round still missed the fixup. The task and running notes shared a 490-byte slot. As the notes grew, only 156 bytes of the task survived. The instructions describing the finding format and asking for the fixup before the review had been clipped. The run scored 13 of 14.

We gave the task its own slot and put the notes with the recent model reply. A regression test fills the notes before checking that the entire task survives. Our live rerun used up the Treg balance, so the changed message layout has deterministic test evidence and an incomplete live rerun.

[Byte-limit failure](https://github.com/TushxrTxndon/prOwl/blob/main/tests/eval/traces/20261128-154751-daab-review-pr-42-partial-refunds-add-partial/trace.jsonl) · [Missed fixup](https://github.com/TushxrTxndon/prOwl/blob/main/tests/eval/traces/20261128-234517-7f40-review-pr-42-partial-refunds-add-partial/trace.jsonl) · [Eval results](https://github.com/TushxrTxndon/prOwl/blob/main/tests/eval/RESULTS.md)

## 3. A hosted model refused an ordinary CI repair

The Sonnet backend twice refused the CI scenario during an otherwise successful evaluation round. The job was to repair an off-by-one error in a demo shop's bulk discount. We treated the refusal as a provider error, retained the failed scenario in the results, and left the queue eligible for a bounded retry. The PR and issue outcomes could succeed on the same round while the CI score still registered the failure.

[CI refusal trace](https://github.com/TushxrTxndon/prOwl/blob/main/tests/eval/traces/20261128-112634-3882-tests-fail-on-main-at-88ec679-tidy-prici/trace.jsonl) · [Eval results](https://github.com/TushxrTxndon/prOwl/blob/main/tests/eval/RESULTS.md)

## 4. Stopping and resuming could race a queued write

Before code freeze we added regressions around monitor path containment, symlink handling, and the Stop/Resume race. Path checks now cover both the route and resolved run directory. A run carries the epoch it started under. Stop advances that epoch, and Resume advances it again. The old run stays stale even if the operator resumes before an action gets a chance to execute. These were pre-release checks, with no production incident to report.

Run `python -m prowl demo-kill` to hold a real Git commit at its last guard, trigger Stop, resume, and attempt stale dispatch against a counted sandbox transport. One run stopped in 8 ms. The Git trace recorded zero commit commands, and no branch or GitHub write survived. The command audits its signed trace and prints the result. Measure it on your machine and expect timing to vary.

[Monitor tests](https://github.com/TushxrTxndon/prOwl/blob/main/tests/test_monitor.py) · [Kill-switch proof](https://github.com/TushxrTxndon/prOwl/blob/main/prowl/kill_demo.py)

[FileClerk](https://fileclerk.co.uk/) sponsors additional Near Miss prizes.

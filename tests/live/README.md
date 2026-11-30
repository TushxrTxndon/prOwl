# Live runs on GitHub

Traces and outputs of prOwl working unattended on [prowl-playground](https://github.com/TushxrTxndon/prowl-playground) on 29 and 30 November 2026, with Claude Opus through Claude Code. Each `trace.jsonl` is the signed, hash-chained audit trail of one run; `outbox/` holds what it produced and `github.json` what it posted.

| Run | What happened | On GitHub |
| --- | --- | --- |
| `20261129-152532-4422-…` | Repo watch found the broken rounding commit, prOwl fixed it and opened a draft PR | [PR #2](https://github.com/TushxrTxndon/prowl-playground/pull/2) |
| `20261129-152619-a413-…` | The failed Actions log reported the same commit again; this duplicate exposed the bug fixed in `ae51093` | [PR #4](https://github.com/TushxrTxndon/prowl-playground/pull/4) |
| `20261129-152707-7136-…` | Review of PR #1 with a line comment, plus a typo fixup on prOwl's own branch | [review](https://github.com/TushxrTxndon/prowl-playground/pull/1), [PR #5](https://github.com/TushxrTxndon/prowl-playground/pull/5) |
| `20261129-152833-77fe-…` | Triage of issue #3 | [comment](https://github.com/TushxrTxndon/prowl-playground/issues/3) |
| `20261130-164306-d321-…` | **Demo video, run 1.** A pushed commit broke 2 of 9 tests; prOwl picked up the failed Actions run, fixed one line and opened a draft PR 38 s after pickup | [PR #8](https://github.com/TushxrTxndon/prowl-playground/pull/8) |
| `20261130-164422-8589-…` | **Demo video, run 2.** A second bad commit; Stop everything was pressed mid-investigation and the run was cancelled 37 ms later. Nothing committed or posted | none, by design |
| `20261130-164444-3764-…` | After Resume, a fresh run (new kill epoch) picked the still-broken commit up again and fixed both regressions | [PR #9](https://github.com/TushxrTxndon/prowl-playground/pull/9) |

Check a chain with `python -m prowl audit tests/live/traces/<run>/trace.jsonl`, or open the published walkthrough and press **Re-check it in your browser**. The HMAC signatures can only be checked with the key on the machine that wrote them; the hash chain can be checked anywhere.

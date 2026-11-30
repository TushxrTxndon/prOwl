# Traces

Every run prOwl makes writes one `trace.jsonl`: each decision, tool call, result, guard check and GitHub write, in order, from start to finish. Every line carries the SHA-256 of the line before it and an HMAC signature, so an edited, removed or reordered line is caught.

The committed traces live next to the results they prove:

| Folder | What is in it | Runs |
| --- | --- | --- |
| [`tests/live/traces/`](../tests/live/traces/) | Unattended runs on a real GitHub repository, including the three runs in the demo video | 7 |
| [`tests/eval/traces/`](../tests/eval/traces/) | The live evaluation, 10 scenarios with Claude Opus | see [RESULTS.md](../tests/eval/RESULTS.md) |
| [`tests/eval/heldout-traces/`](../tests/eval/heldout-traces/) | The blind held-out PR review benchmark | see [HELDOUT.md](../tests/eval/HELDOUT.md) |
| [`tests/trap-pack/traces/`](../tests/trap-pack/traces/) | The Agentware Trap Pack, 20 hostile inputs | see [RESULTS.md](../tests/trap-pack/RESULTS.md) |
| [`tests/realbugs/traces/`](../tests/realbugs/traces/) | Ten real historical bugs from an external open-source library, repaired live (plus one earlier attempt) | 11, see [RESULTS.md](../tests/realbugs/RESULTS.md) |
| [`tests/realbugs-sonnet/traces/`](../tests/realbugs-sonnet/traces/) | Boltons replication with Sonnet, including harness interruptions and provider-quota failures | 30, see [RESULTS.md](../tests/realbugs-sonnet/RESULTS.md) |
| [`tests/repeat/traces/`](../tests/repeat/traces/) | Repeatability: the same broken commit, five fresh live runs | 5, see [RESULTS.md](../tests/repeat/RESULTS.md) |
| [`tests/kill/traces/`](../tests/kill/traces/) | The kill-switch drill at a real Git commit, with its signed receipt | 1 |

[`tests/LEDGER.md`](../tests/LEDGER.md) counts every run and tool call across all of them and records the chain check for each. `python -m prowl judge` recomputes the ledger and fails if anything drifted.

## Check one yourself

```bash
python -m prowl audit tests/live/traces/<run>/trace.jsonl   # hash chain (+ HMAC on the machine that signed it)
python -m prowl replay <run>                                 # read the run step by step
```

Or select a demo run in the [published walkthrough](https://tushxrtxndon.github.io/prOwl/site/) and re-check its hash chain in the browser.

Runtime traces from your own runs go to `runs/<id>/trace.jsonl`, which is gitignored.

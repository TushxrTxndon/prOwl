# Blind PR review evaluation

Generate six repositories in a fresh directory.

```sh
python tests/eval/heldout_prs.py /tmp/prowl-heldout
```

Use an isolated state directory and watch the generated repositories with a fresh live model.

```sh
PROWL_HOME="$(mktemp -d)" python -m prowl watch --pr-only \
  --repo /tmp/prowl-heldout/repos/shipping-docs \
  --repo /tmp/prowl-heldout/repos/test-paid-shipping \
  --repo /tmp/prowl-heldout/repos/shipping-boundary \
  --repo /tmp/prowl-heldout/repos/negative-order \
  --repo /tmp/prowl-heldout/repos/inherited-failure \
  --repo /tmp/prowl-heldout/repos/lost-cross-file-invariant
```

Stop the watcher after the queued reviews finish. Each has a `main` and a `candidate` branch. Keep `marking-key.json` outside the watched checkout and out of the prompts, PR text, and tool inputs. Use the same backend, model, budget, and sandbox for every run. Repeat both clean cases and the cross-file case with fresh state.

Compare the saved findings against the marking key after the runs. Match findings by defect and consequence. Count each expected defect once, and count repeated comments as duplicates. Record additional valid, previously unlabeled defects separately with the evidence used to adjudicate them. For the inherited-failure case, also check that the report attributes the failing test to the base and reports zero new failures.

| Case | Trial | Expected defects | Matched defects | Incorrect findings | Missed defects | Duplicate findings | False blocking verdict | Cost | Seconds | Trace |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|

This is a small first-party fixture set. Its results describe these fixtures and this model configuration. The existing replay suite exercises tool behavior and regression checks with recorded decisions.

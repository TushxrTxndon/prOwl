# Review: README shipping note matches pricing logic

**Verdict: Comment**

What changed: the PR adds a new README.md with one line: "Shipping costs $4.50 below $50 and is free from $50."

Evidence:
- pricing.py:3 is `return 0 if subtotal_cents >= 5_000 else 450`. A subtotal below $50 costs $4.50 and exactly $50 or more is free. The README states this correctly, including the boundary.
- pricing.py:2 has the docstring "Shipping is free at $50 or above." It agrees with the README.
- compare_tests: the PR head passed (2 tests) and the merge base passed (2 tests). No new failure IDs.
- No review guidelines match at the merge base.

Coverage: I opened the only changed file, README.md, in full with read_diff. Nothing is unreviewed. The test suite is small (2 tests). I did not check whether it covers the $50 boundary.

Findings: none blocking. The patch has no cosmetic problems, so I pushed no fixup.

Suggestion for a human: if the shipping threshold or fee changes in pricing.py, update the README with it. The README hard-codes the values.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (2 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

_Posted by prOwl, an AI agent._

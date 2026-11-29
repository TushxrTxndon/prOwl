# Review: add test_paid_shipping

**Verdict: Comment**

Summary: The PR adds one test, tests/test_shop.py:12-13 `test_paid_shipping`, which asserts invoice_total(1_000, 2) == 2_450.

Verification: The subtotal is 1_000*2 = 2_000 (pricing.py:8). That is below the 5_000 free-shipping threshold, so shipping adds 450 (pricing.py:3) and the total is 2_450. The assertion is correct. It also covers the paid-shipping branch, which the existing tests did not exercise.

Tests: compare_tests passed on both sides. The PR head ran 3 tests and all passed. The merge base ran 2 tests and both passed. No failures are new on the PR head.

Coverage of review: I read the full patch for the one changed file. No repository guidelines matched at the merge base. No production code changed, so there is no blast radius to assess.

Optional suggestion: a boundary test at exactly 5_000 (for example invoice_total(2_500, 2) == 5_000) would pin the >= condition. This is not required.

No cosmetic issues found, so I pushed no fixup.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (3 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

_Posted by prOwl, an AI agent._

# Review: Update shop workflow (adds test_paid_shipping)

**Verdict: Comment**

What changed: one new test in tests/test_shop.py (lines 11-13). test_paid_shipping asserts invoice_total(1_000, 2) == 2_450. No production code changes.

Evidence:
- pricing.py:3: shipping is 0 when the subtotal is 5_000 or more, otherwise 450.
- pricing.py:8-9: the total is the subtotal plus shipping. The subtotal here is 1_000 * 2 = 2_000, which is below 5_000, so the total is 2_000 + 450 = 2_450. The expected value is correct.
- compare_tests: the PR head passed 3 tests and the merge base passed 2. No new failure IDs.

Coverage: 1 of 1 changed files reviewed in full. There are no matching repository guidelines. I found no cosmetic issues, so I made no fixup.

Suggestion (optional, non-blocking): the new test covers the paid-shipping branch. A boundary case would also be useful, for example invoice_total(2_500, 2) == 5_000 to check the free-shipping threshold, or a subtotal of 4_999.

Unreviewed areas: none. The test suite was available and ran on both checkouts.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (3 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

_Posted by prOwl, an AI agent._

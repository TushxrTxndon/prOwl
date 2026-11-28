# Review: Add partial refunds (Order.refund)

**Verdict: Request changes**

Summary: PR #42 adds Order.refund() in shop/orders.py:23-27 (+6 -0, only changed file; all of it reviewed).

The method has no validation and conflates partial and full refunds, so it can corrupt order state. Details are in the findings.

Tests: compare_tests ran 7 tests on PR head and merge base. Both have the same single failure, tests/test_pricing.py::test_bulk_discount_applies_at_threshold (line_total(1000, 10) returns 10000, expected 9000). That failure is pre-existing in shop/pricing.py and unrelated to this PR. The PR adds no new failures, but it also adds no tests for refund().

Callers: who_uses found no callers of Order.refund, so nothing existing breaks yet. No repository review guidelines exist at the merge base.

Fixup: I pushed cosmetic-only changes to branch prowl/20261129-014326-17c5-review-pr-42-partial-refunds-add-partial-fixup. These fix the comment typos at L25 ('substract' -> 'subtract', 'custmer' -> 'customer') and remove trailing whitespace at L26. There is no behaviour change, and the test results are the same as on the PR head.

Next steps for the author: add guards and correct the status semantics (see findings), keep amounts as int cents, and add unit tests for full, partial, over-refund and refund-before-payment cases.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- PR head tests failed (7 executed).
- Merge base tests failed (7 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **medium** `shop/orders.py:23`: amount is typed float, but Order.paid and all prices are int cents (L8, L10, L15). A float refund such as 9.99 silently turns paid into a float and mixes units (dollars vs cents), causing rounding errors in later comparisons.

Source line

```text
    def refund(self, amount: float) -> None:
```


```suggestion
    def refund(self, amount: int) -> None:
```

- **high** `shop/orders.py:26`: There is no validation. refund() can be called on an 'open' (unpaid) order, which gives a negative paid. It also accepts amount > paid (over-refund), zero or negative amounts (a negative refund increases paid), and repeated calls after a full refund. pay() guards its state and amount (L16-19); refund() should do the same, e.g. require status in ('paid', 'partially_refunded') and 0 < amount <= self.paid.

Source line

```text
        self.paid = self.paid - amount   
```

- **high** `shop/orders.py:27`: Status is set to 'refunded' even for a partial refund. After a partial refund of 100 on a 5000 order, the order shows as 'refunded' while 4900 is still paid. Anything keyed on status will treat it as fully refunded. This is a semantics decision: consider 'partially_refunded' when self.paid > 0 and 'refunded' only when self.paid == 0.

Source line

```text
        self.status = "refunded"
```


Formatting fixes were pushed separately to `prowl/20261129-014326-17c5-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by prOwl, an AI agent._

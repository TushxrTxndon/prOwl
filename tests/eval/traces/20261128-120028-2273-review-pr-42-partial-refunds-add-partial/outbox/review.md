# Review: PR #42 Add partial refunds

**Verdict: Request changes**

Adds Order.refund() (shop/orders.py:23-27). The method has no guards: it accepts any amount, works on any order status, and always marks the order 'refunded', even when only part of the payment was returned. It also uses a float amount while the rest of the model uses integer cents. The PR adds no tests (the description says they will come later).

Tests: 1 failed, 6 passed. The failure is tests/test_pricing.py:12 (test_bulk_discount_applies_at_threshold: line_total(1000,10) returns 10000, expected 9000). It is in shop/pricing.py, which this PR does not touch, so it already existed and was not caused by this PR. A fix for that failure is already proposed in an earlier run.

Cosmetic fixup: I pushed comment typo fixes ('substract' to 'subtract', 'custmer' to 'customer') and removed trailing whitespace on L26. These are on my own branch prowl/20261128-120028-2273-review-pr-42-partial-refunds-add-partial-fixup and do not change behaviour. The test results were the same after the change.

Next: add validation, decide how partially refunded orders should be represented (this is a product decision), switch the amount to int cents, and add tests.

## Line comments

- **high** `shop/orders.py:26`: No validation. A refund can be applied to an order that is open or already refunded, the amount can be zero or negative, and it can be more than self.paid. Any of these can leave paid negative or larger than the amount paid. Check status == 'paid' and require 0 < amount <= self.paid; raise ValueError otherwise, the same way pay() does.
- **medium** `shop/orders.py:27`: The status is set to 'refunded' even for a partial refund. The order then looks fully refunded, and any further partial refund would go through on an order that is not in the 'paid' state. Consider 'refunded' only when paid reaches 0, and a 'partially_refunded' status (or keep 'paid') otherwise. This needs a product decision.
- **medium** `shop/orders.py:23`: amount is typed as float, but money in this model is integer cents (paid: int, pay(amount: int)). Floats will bring rounding errors into paid.

```suggestion
    def refund(self, amount: int) -> None:
```

- **medium** `shop/orders.py:24`: New behaviour with no tests. Add tests for a full refund, a partial refund, an amount above paid, a zero or negative amount, and a refund on an order that has not been paid.

Formatting fixes were pushed separately to `prowl/20261128-120028-2273-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by prOwl, an AI agent._

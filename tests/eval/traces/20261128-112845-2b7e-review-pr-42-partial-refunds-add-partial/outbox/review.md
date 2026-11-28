# Review: Add partial refunds (PR 42)

**Verdict: Request changes**

Adds Order.refund() at shop/orders.py:23-27. The method has no validation and always marks the order 'refunded', including after a partial refund. It also takes a float, while all money in this model is integer cents. The PR adds no tests (the commit message defers them to a later PR).

Cosmetic fixup pushed to nightshift/20261128-112845-2b7e-review-pr-42-partial-refunds-add-partial-fixup. It fixes the comment typos at L25 and the trailing whitespace at L26, and leaves the syntax tree unchanged.

Test run: 6 passed, 1 failed (tests/test_pricing.py:12, test_bulk_discount_applies_at_threshold, got 10000 instead of 9000). This failure is not caused by this PR. It comes from shop/pricing.py:10, which uses `qty > BULK_THRESHOLD` where it should use `>=`. It already fails on main at 77075e4, and the earlier nightshift fix branch for that commit addresses it. Rebase once that lands.

Next steps for the author: settle on integer cents, add the guards, decide on a partial-refund status, and add tests for full, partial, over-refund and refund-before-payment cases.

## Line comments

- **medium** `shop/orders.py:23`: The amount is typed float, but Order.paid and pay() use int cents. Subtracting a float from paid turns it into a float and allows rounding errors in money values.

```suggestion
    def refund(self, amount: int) -> None:
```

- **high** `shop/orders.py:26`: There is no validation. The method will refund an order that is open or already refunded, accept zero or negative amounts, and allow refunds larger than the amount paid, which makes paid negative. It should require status == 'paid' (or partially refunded) and 0 < amount <= self.paid, and raise ValueError otherwise, the same way pay() does.
- **medium** `shop/orders.py:27`: The status is set to 'refunded' even after a partial refund. A later partial refund would then be blocked, or the order state would be misleading. Only set 'refunded' when self.paid reaches 0, and use a separate state such as 'partially_refunded' otherwise. Which state names to use is a product decision.
- **medium** `shop/orders.py:24`: The PR adds no tests for refund(). Money-moving code should land with tests for full and partial refunds and for the rejected cases.

Formatting fixes were pushed separately to `nightshift/20261128-112845-2b7e-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by Nightshift, an AI agent._

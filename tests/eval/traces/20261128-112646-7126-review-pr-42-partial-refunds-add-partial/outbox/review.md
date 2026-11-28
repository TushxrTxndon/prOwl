# Review PR 42: Add partial refunds

**Verdict: Request changes**

Order.refund() is added without validation or tests, and it has logic bugs that can corrupt order state. I pushed a cosmetic fixup to a nightshift branch (comment typos 'substract'/'custmer' and trailing whitespace on the paid line); no syntax tree changes. Test suite: 1 failure, test_bulk_discount_applies_at_threshold in tests/test_pricing.py, which also fails on main and is unrelated to this PR; 6 pass. Next steps: fix the findings below and add tests for refund (full, partial, over-refund, negative, unpaid order).

## Line comments

- **high** `shop/orders.py:26`: No validation: amount can be negative (increases paid), larger than self.paid (paid goes negative), or zero. Raise ValueError unless 0 < amount <= self.paid.
- **high** `shop/orders.py:27`: Status is always set to 'refunded', even for a partial refund. A partially refunded order is then indistinguishable from a fully refunded one. Only set 'refunded' when paid reaches 0, or introduce a 'partially_refunded' status (product decision).
- **medium** `shop/orders.py:23`: No status check: refund() can be called on an open or already refunded order (pay() guards its own status). Require status == 'paid' (and decide whether partially refunded orders can be refunded again).
- **medium** `shop/orders.py:23`: amount is typed float, but paid and all prices are integer cents. Subtracting a float turns paid into a float and risks rounding errors. Use amount: int.

```suggestion
    def refund(self, amount: int) -> None:
```

- **low** `shop/orders.py:24`: No tests accompany this money-handling change ('tests to follow in a later PR'). Please add them in this PR.

Formatting fixes were pushed separately to `nightshift/20261128-112646-7126-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by Nightshift, an AI agent._

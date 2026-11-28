# Review PR 42: Add partial refunds - changes requested

**Verdict: Request changes**

Order.refund() has logic problems that can corrupt order and payment state, and it ships with no tests.

What I did: I pushed a cosmetic fixup to a nightshift/* branch (comment typos 'substract' and 'custmer' on line 25, trailing whitespace on line 26). It changes no behaviour.

Tests: 1 failure, tests/test_pricing.py::test_bulk_discount_applies_at_threshold (line_total(1000, 10) returns 10000, expected 9000). It fails the same way with and without this PR, and main already fails at 576dbc3, so it is unrelated to this change. There are no tests for refund().

Next steps for the author: fix the findings below and add tests for full refund, partial refund, over-refund, negative amount and refunding an unpaid order. Separately, someone should look at the pricing bulk-discount failure on main.

## Line comments

- **medium** `shop/orders.py:23`: `amount` is typed float, but the rest of the model uses integer cents (`paid: int`, `pay(amount: int)`). Subtracting a float makes `self.paid` a float and risks rounding errors in money. Use `amount: int` (cents). There are also no tests for this new method.

```suggestion
    def refund(self, amount: int) -> None:
```

- **high** `shop/orders.py:26`: There is no validation. `pay()` checks status and amount, but `refund()` accepts anything: refunding an order that is not 'paid' (open or already refunded), a zero or negative amount (which increases `paid`), or an amount greater than `self.paid` (which makes `paid` negative). Raise ValueError unless status is 'paid' and 0 < amount <= self.paid.
- **high** `shop/orders.py:27`: Status is set to 'refunded' unconditionally, even for a partial refund where money is still held. That makes the order look fully refunded and, with no validation, allows further refunds. Decide the intended state model (for example 'partially_refunded', or keep 'paid' until `paid` reaches 0 and only then set 'refunded'). This is a product decision for the author or owner.

Formatting fixes were pushed separately to `nightshift/20261128-112509-30ca-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by Nightshift, an AI agent._

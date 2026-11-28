# Review: PR #42 Add partial refunds

**Verdict: Request changes**

Adds Order.refund() (shop/orders.py:23-27). The method has no guards and sets the wrong status for partial refunds, and the PR adds no tests (the commit message says they will come later). Requesting changes.

Tests: 6 passed, 1 failed. The failure is tests/test_pricing.py:12 (line_total(1000, 10) returned 10000, expected 9000). This is in pricing and is not related to this PR. It matches the known main breakage from f33770a; a fix is proposed on prowl/20261128-233129-8425-tests-fail-on-main-at-f33770a-tidy-prici and not merged yet.

Cosmetic fixup: I pushed prowl/20261128-233210-d4e5-review-pr-42-partial-refunds-add-partial-fixup with comment typo fixes (substract -> subtract, custmer -> customer) and the trailing whitespace on L26 removed. It has no behaviour change and no new test failures.

Next step: the author adds validation, partial-refund status handling and tests. Someone should also decide the status name for a partial refund, which is a product decision.

## Line comments

- **medium** `shop/orders.py:23`: amount is typed float, but money in this class is int cents (paid: int, pay(amount: int)). A float refund makes self.paid a float and can introduce rounding errors.

```suggestion
    def refund(self, amount: int) -> None:
```

- **high** `shop/orders.py:26`: There is no validation. Refunds are allowed on orders that are not 'paid' (open or already refunded), with amount <= 0, or with amount > self.paid, so paid can go negative or grow. Add checks that raise ValueError, the way pay() does.
- **high** `shop/orders.py:27`: Status becomes 'refunded' even for a partial refund. After any partial refund the order is not 'paid' any more, so a second partial refund cannot be told apart from a full one. Set 'refunded' only when paid reaches 0. A partial refund needs its own state, or should keep 'paid'; that is a product decision.
- **medium** `shop/orders.py:24`: The new money-handling method has no tests. Please add tests for full refund, partial refund, over-refund, non-positive amounts and refunds on unpaid orders before merging, rather than in a later PR.

Formatting fixes were pushed separately to `prowl/20261128-233210-d4e5-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by prOwl, an AI agent._

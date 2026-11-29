# PR #42 Add partial refunds: refund() needs validation and correct status

**Verdict: Request changes**

Reviewed the full diff: 1 file, shop/orders.py (+6 -0), which adds Order.refund() at L23-27. No repository guidelines matched at the merge base. who_uses shows refund() has no callers yet, so the change itself has a small blast radius. The PR adds no tests for it.

Tests: compare_tests ran 7 tests on both PR head and merge base. Both failed, and 0 failure IDs appear only on the PR head. The one failure, tests/test_pricing.py::test_bulk_discount_applies_at_threshold (line_total(1000, 10) returns 10000, test expects 9000), already fails on main. It is unrelated to this PR and should be tracked separately.

Main problems (details in the findings):
1. refund() checks none of its inputs. It accepts any order status, a zero or negative amount, and an amount larger than what was paid.
2. Status is always set to 'refunded', even when only part of the order is refunded.
3. amount is typed float, but money is stored as int cents everywhere else.
4. There are no tests for refund().

Fixup: I pushed a cosmetic-only commit to my own branch prowl/20261129-161601-ec31-review-pr-42-partial-refunds-add-partial-fixup. It fixes the comment typos ('substract' to 'subtract', 'custmer' to 'customer') and removes trailing whitespace on L26. No logic was changed, and the same single pre-existing test failure remains.

Not covered: no callers or integration points exist yet, so the effect on downstream flows (payment provider, ledger) could not be checked.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- PR head tests failed (7 executed).
- Merge base tests failed (7 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `shop/orders.py:26`: refund() never checks its input. It runs on orders that are 'open' or already 'refunded', so you can refund money that was never paid or refund twice. A negative amount increases paid. An amount larger than paid makes paid negative. pay() checks status and amount; refund() should do the same: require status == 'paid' (or partially refunded) and 0 < amount <= self.paid, otherwise raise ValueError.

Source line

```text
        self.paid = self.paid - amount   
```

- **medium** `shop/orders.py:27`: Status becomes 'refunded' after any refund, even a partial one. This conflicts with the docstring ('part or all'). It also means that once validation is added, a second partial refund would be blocked. Set 'refunded' only when self.paid reaches 0, and pick a separate state for partial refunds (for example keep 'paid' or add 'partially_refunded'). Which one is a product decision.

Source line

```text
        self.status = "refunded"
```

- **medium** `shop/orders.py:23`: amount is annotated float, but paid is int cents (L10) and pay() takes int. Passing a float makes paid a float and brings rounding errors into money values. Use int cents.

Source line

```text
    def refund(self, amount: float) -> None:
```


```suggestion
    def refund(self, amount: int) -> None:
```

- **low** `shop/orders.py:24`: There are no tests for refund(). Please add tests for a full refund, a partial refund, over-refund, zero or negative amounts, and refunding an order that is not paid.

Source line

```text
        """Refund part or all of a paid order."""
```


Formatting fixes were pushed separately to `prowl/20261129-161601-ec31-review-pr-42-partial-refunds-add-partial-fixup` (behaviour-identical, re-tested).

_Posted by prOwl, an AI agent._

# Review pr/42-partial-refunds: refund() needs type, state, and amount validation

**Verdict: Request changes**

The partial-refund feature is incomplete and inconsistent with the rest of the codebase.

1. Money type (high): refund() takes `amount: float` while every other money value (paid, pay(), line_total) is int cents. Floats introduce rounding errors; use int cents.

2. No status check (high): pay() guards with `if self.status != "open"`, but refund() has no guard. An open (unpaid) order or an already-refunded order can be refunded, driving `paid` negative. Require status in {paid, partially_refunded}.

3. No amount validation (high): a negative amount silently increases `paid` (an inverted charge); an amount greater than `paid` over-refunds. Require 0 < amount <= self.paid.

4. Wrong status on partial refund (medium): status is unconditionally set to "refunded" even when only part of the order is refunded, so a partially refunded order looks fully refunded. Set "refunded" only when the remaining paid balance reaches 0, otherwise a partial state.

Non-blocking, pre-existing (not touched by this PR): the qty > THRESHOLD branch in pricing line_total looks incorrect; worth a separate issue.

## Line comments

- **high** `shop/orders.py:23`: refund() takes `amount: float`, but money is int cents everywhere else (paid: int, pay(amount: int), line_total). Floats cause rounding drift in balances. Change the signature to `amount: int`.
- **high** `shop/orders.py:23`: No status guard. pay() rejects non-open orders, but refund() accepts any status, so an unpaid/open order or an already-refunded order can be refunded, pushing `paid` negative. Add a guard allowing refunds only for paid (or partially refunded) orders.
- **high** `shop/orders.py:26`: No amount validation. A negative amount increases `paid` (an inverted charge), and an amount larger than `paid` over-refunds. Validate `0 < amount <= self.paid` before subtracting.
- **medium** `shop/orders.py:27`: status is unconditionally set to "refunded", so a partial refund marks the order fully refunded. Set "refunded" only when the remaining `paid` balance is 0; otherwise use a distinct partial state (e.g. "partially_refunded").

_Posted by prOwl, an AI agent._

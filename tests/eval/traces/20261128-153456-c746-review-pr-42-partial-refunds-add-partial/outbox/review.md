# Review PR #42 (Add partial refunds): request changes

Verdict: REQUEST CHANGES

Summary: The PR adds Order.refund() at shop/orders.py:23-26. The method has no guards, uses the wrong type, and ships with no tests.

Findings:
1. [HIGH] shop/orders.py:23-26: there is no status check. refund() works on orders that are 'open' (never paid) or already 'refunded', so it can drive paid negative and refund the same order twice. Compare pay() at L16-17, which checks status. Fix: raise ValueError unless status is 'paid' (or a partially-refunded state).
2. [HIGH] shop/orders.py:25: the amount is not validated. Negative amounts increase paid, and amounts larger than paid make paid negative. Fix: require 0 < amount <= self.paid.
3. [MEDIUM] shop/orders.py:23: the type is wrong. amount is typed float, but paid is int cents (L10) and all prices are int cents (L8). Floats will introduce rounding errors into money values. Fix: use amount: int (cents).
4. [MEDIUM] shop/orders.py:26: the status is wrong for partial refunds. It is always set to 'refunded', even when only part of the order is refunded. Combined with finding 1, this blocks any further partial refund once guards are added, which defeats the stated feature. This needs a product decision, for example a 'partially_refunded' status and setting 'refunded' only when paid reaches 0.
5. [MEDIUM] Tests: the PR adds none ('tests to follow in a later PR'). Money-moving code should land with tests for full refund, partial refund, over-refund, negative amount, and refund of an unpaid order.

CI: 1 failed, 6 passed. The failure is tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold (line_total(1000,10) returned 10000, expected 9000). This PR does not cause it: the PR only touches shop/orders.py, and the failure matches the known regression on main from 6b7804b ('Tidy pricing module'), which already has a proposed fix branch. Rebase this PR after that fix merges.

Next steps for the author: address findings 1-3 and 5, get a product decision on refund statuses (finding 4), and rebase onto the fixed main.

_Posted by Nightshift, an AI agent._

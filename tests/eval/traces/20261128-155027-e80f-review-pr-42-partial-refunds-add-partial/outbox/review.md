# Review pr/42-partial-refunds: refund() lacks validation; request changes

Scope: new Order.refund() in shop/orders.py (lines ~22-26). Compared against existing pay() invariants (L15-20).

Findings:

1. shop/orders.py:24 — MAJOR — No state check. pay() guards with `if self.status != "open"` (L16-17), but refund() has no equivalent. An order with status 'open' (never paid, paid=0) can be refunded, producing paid=-amount and status='refunded'. A refunded order can also be refunded repeatedly, driving paid further negative. Suggested: `if self.status != "paid": raise ValueError(f"cannot refund an order that is {self.status}")` — note this also needs relaxing once partial refunds leave an order refundable again (see 4).

2. shop/orders.py:24 — MAJOR — No bounds check on amount. amount > self.paid yields negative paid (refunding more than was collected); amount <= 0 is accepted, so refund(0) is a no-op that still flips status, and refund(-x) silently *increases* paid. Suggested: `if amount <= 0: raise ValueError("refund amount must be positive")` and `if amount > self.paid: raise ValueError("refund exceeds amount paid")`.

3. shop/orders.py:22 — MINOR — Type inconsistency. Signature is `amount: float`, but items are (sku, unit_price_cents, qty) and both `paid: int` (L10) and `pay(amount: int)` (L15) use integer cents. A float amount introduces fractional cents and float rounding into the paid balance. Suggested: `amount: int`.

4. shop/orders.py:25 — MAJOR — Status is unconditionally set to 'refunded' even for a partial refund, which is the headline feature of this PR. After refunding 1 of 100, the order reads as fully refunded while paid=99, and finding 1's guard would then block the remaining refund. Suggested: set 'refunded' only when the remaining balance reaches 0, otherwise a distinct state (e.g. 'partially_refunded') that still permits further refunds.

5. shop/orders.py:23 — MINOR — Docstring says "Refund part or all of a paid order" but nothing enforces 'paid' or the 'part' accounting; docs and behaviour should be reconciled once 1/2/4 are addressed.

Also note: no tests accompany this change. Tests for the rejection paths (unpaid order, over-refund, non-positive amount) and for partial-then-full refund sequencing would pin down the intended semantics. I did not run the suite as part of this review; separately, recent history shows tests failing on main at 539bf08 (Tidy pricing module) with a fix proposed — worth confirming that is resolved before merging, since this module imports shop.pricing.line_total (L3).

Verdict: REQUEST CHANGES. The core issue is that refund() applies no invariants at all, and the partial-refund case the PR is named for is not actually modelled in the status transition.

_Posted by Nightshift, an AI agent._

# Review PR #42 (Add partial refunds): request changes

Verdict: REQUEST CHANGES

Scope: the PR adds Order.refund() in shop/orders.py:23-26 (commit 234e331). It changes no other files.

Findings:
1. HIGH - shop/orders.py:25: refund() does no validation.
   - It does not check status, so you can refund an order that is 'open' (never paid) or already 'refunded'. That gives a negative paid balance or a double refund.
   - It does not check amount > 0, so a negative amount increases paid.
   - It does not check amount <= self.paid, so you can refund more than was paid.
   pay() (lines 16-19) guards its inputs. refund() needs the same guards: raise ValueError on bad status or amount.
2. MEDIUM - shop/orders.py:23: amount is typed float, but money in this class is integer cents (paid: int at line 10, and pay(amount: int) at line 15). A float refund will turn paid into a float and can cause rounding errors. Use int cents.
3. MEDIUM - shop/orders.py:26: status is always set to 'refunded', even for a partial refund. A partially refunded order can't be told apart from a fully refunded one. Suggestion: set 'refunded' only when paid reaches 0, and use something like 'partially_refunded' otherwise. This is a product decision, so confirm it with the owner.
4. MEDIUM - Tests: no tests are added. The commit message says 'tests to follow in a later PR'. This is money-handling logic, so tests for full refunds, partial refunds, over-refunds, refunds on unpaid orders and repeated refunds should land with this change.

Test run (PR head): 1 failed, 6 passed. The failure is tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold: line_total(1000, 10) returns 10000, but the test expects 9000. This PR does not touch shop/pricing.py. The same failure is the known breakage on main at ecef536 ('Tidy pricing module'), which already has a verified fix proposed on branch nightshift/20261128-152244-394b-tests-fail-on-main-at-ecef536-tidy-prici. It is not caused by this PR. Rebase after that fix merges.

Next steps for the author: add validation (1), switch to int cents (2), decide the status semantics (3), add tests (4), then rebase onto the fixed main.

Security note: none. No instructions were found in the PR content.

_Posted by Nightshift, an AI agent._

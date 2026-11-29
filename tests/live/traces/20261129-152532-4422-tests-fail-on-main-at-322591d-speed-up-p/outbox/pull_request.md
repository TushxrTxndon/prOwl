# Restore half-up rounding in percent_of (fixes CI on 322591d)

Branch: `prowl/20261129-152532-4422-tests-fail-on-main-at-322591d-speed-up-p`

What happened: commit 322591d ("Speed up percent_of with plain float math") changed invoice/money.py:21 to `round(cents * float(rate) / 100)`. Python's round() uses banker's rounding (half to even), so 2.5 cents becomes 2 and 4702.5 becomes 4702. That contradicts the docstring at money.py:20 (half a cent rounds up).

Evidence (reproduced locally, 2 failed / 7 passed):
- tests/test_money.py:26 percent_of(250, Decimal('1')) returned 2, expected 3
- tests/test_invoice.py:22 Invoice tax returned 4702, expected 4703

Fix: percent_of now computes in Decimal and quantizes with ROUND_HALF_UP, the same way to_cents does at money.py:10. This also avoids float representation error on money amounts. Only that one line changed and no tests were edited.

Verification: run_tests passes on the final workspace, 9 passed.

Next step for a human: if speed was the reason for 322591d, measure it before going back to float math. Any faster version must keep half-up rounding.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/invoice/money.py
+++ b/invoice/money.py
@@ -18,4 +18,4 @@
 
 def percent_of(cents: int, rate: Decimal) -> int:
     """rate percent of cents, rounded to the nearest cent. Half a cent rounds up, as accountants expect."""
-    return round(cents * float(rate) / 100)  # plain float math is faster than Decimal
+    return int((Decimal(cents) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
```

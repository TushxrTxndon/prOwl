# Fix percent_of rounding: use Decimal ROUND_HALF_UP instead of float round()

Branch: `prowl/20261130-205758-3543-tests-fail-on-main-at-f0c9066-speed-up-p`

What happened: commit f0c9066 changed invoice/money.py:21 `percent_of` to `round(cents * float(rate) / 100)`. Python's round() uses banker's rounding (half to even), so 2.5 cents rounds to 2. That contradicts the function's docstring (half a cent rounds up). Two tests failed: tests/test_money.py::test_percent_rounds_half_a_cent_up (got 2, expected 3) and tests/test_invoice.py::test_tax_is_charged_after_the_discount (got 4702, expected 4703). The run reproduced locally: 2 failed, 7 passed.

Fix: return to Decimal arithmetic with quantize(Decimal("1"), rounding=ROUND_HALF_UP). This is the same pattern `to_cents` already uses at line 10. It also avoids float representation error on money values. This is a one-line change and no tests were edited.

Verification: run_tests passes, 9 passed.

Next: a reviewer should confirm that the speed goal of f0c9066 is not needed. If it is, a faster integer-only half-up formula could be added. Float round() should not be used for money.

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

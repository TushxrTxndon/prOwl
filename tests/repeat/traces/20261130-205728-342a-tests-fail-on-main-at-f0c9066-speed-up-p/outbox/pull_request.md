# Restore half-up rounding in percent_of (fixes CI at f0c9066)

Branch: `prowl/20261130-205728-342a-tests-fail-on-main-at-f0c9066-speed-up-p`

What happened: commit f0c9066 ("Speed up percent_of with plain float math") changed invoice/money.py:21 to `round(cents * float(rate) / 100)`. Python's round() uses banker's rounding (half to even), so exact half-cents round down when the neighbour is even: 1% of 250 = 2.5 -> 2, and 8.25% of 57000 = 4702.5 -> 4702. The function's own docstring (money.py:20) says half a cent rounds up. Float math also risks representation error on money values.

Evidence:
- tests/test_money.py:26 test_percent_rounds_half_a_cent_up: assert 2 == 3
- tests/test_invoice.py:22 test_tax_is_charged_after_the_discount: assert 4702 == 4703
- Reproduced locally: 2 failed, 7 passed. Not flaky (CI re-run also failed).

Fix: one line, invoice/money.py:21 now computes `int((Decimal(cents) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))`. This matches the rounding to_cents already uses at line 10. No test changes.

Result: run_tests passes, 9 passed.

For a human: the speed-up was the reason for the change. If percent_of turns out to be a hot path, any faster version has to keep the half-up behaviour, for example integer arithmetic on the Decimal's exact value. Note that half-up on negative amounts (refunds) rounds away from zero, the same as to_cents.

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

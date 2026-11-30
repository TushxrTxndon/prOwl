# Restore half-up rounding in percent_of

Branch: `prowl/20261130-205658-238d-tests-fail-on-main-at-f0c9066-speed-up-p`

What happened: commit f0c9066 changed percent_of (invoice/money.py:21) to `round(cents * float(rate) / 100)`. Python's round() uses banker's rounding (half to even), so exact half cents round down to an even number: percent_of(250, Decimal('1')) gives 2 instead of 3, and 8.25% of 57000 cents (4702.5) gives 4702 instead of 4703. That contradicts the function's docstring ('Half a cent rounds up') and the half-up rounding used by to_cents (money.py:10). Float math can also misplace values near .5 for some rates.

Evidence: tests/test_money.py:26 test_percent_rounds_half_a_cent_up (2 != 3) and tests/test_invoice.py:22 test_tax_is_charged_after_the_discount (4702 != 4703). I reproduced both locally: 2 failed, 7 passed.

Fix: compute with Decimal and quantize using ROUND_HALF_UP:
`return int((Decimal(cents) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))`
This is a one-line change and no tests were modified.

Verification: the full suite passes after the change (9 passed).

Next step for a human: if the speedup from f0c9066 is still wanted, it needs integer arithmetic with explicit half-up handling, not float round().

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

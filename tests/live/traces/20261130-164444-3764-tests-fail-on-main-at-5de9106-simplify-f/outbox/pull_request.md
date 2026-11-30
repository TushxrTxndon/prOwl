# Fix format_cents losing the minus sign and percent_of rounding half-cents down

Branch: `prowl/20261130-164444-3764-tests-fail-on-main-at-5de9106-simplify-f`

CI failed on main at 5de9106 'Simplify format_cents'. I reproduced it with run_tests: 3 failed, 6 passed.

Root causes (invoice/money.py):
1. format_cents (line 14): sign was hard-coded to "" before abs(cents), so negative amounts lost their minus sign. format_cents(-5) returned '$0.05' instead of '-$0.05' (tests/test_money.py:21). Fix: sign = "-" if cents < 0 else "".
2. percent_of (line 21): it used float math with round(). Python's round() rounds half to even, which contradicts the docstring ('Half a cent rounds up'). So percent_of(250, 1%) returned 2 instead of 3 (tests/test_money.py:26), and Invoice.tax() returned 4702 instead of 4703 for 4702.5 cents (tests/test_invoice.py:22). Fix: compute in Decimal and quantize with ROUND_HALF_UP, the same approach to_cents already uses at line 10.

Blast radius: who_uses shows percent_of is called only in invoice/invoice.py:43 (volume discount) and :46 (tax), plus the tests. The new rounding only changes results that land exactly on half a cent, and those now round up as documented. Converting through Decimal also avoids float representation error.

Verification: run_tests on the final workspace gives 9 passed. No tests were modified.

For reviewers: the percent_of change alters the discount and tax amounts produced at exact half-cents, matching the documented behaviour and the tests. Please confirm this is the intended billing behaviour.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/invoice/money.py
+++ b/invoice/money.py
@@ -11,11 +11,11 @@
 
 
 def format_cents(cents: int) -> str:
-    sign = ""
+    sign = "-" if cents < 0 else ""
     cents = abs(cents)
     return f"{sign}${cents // 100:,}.{cents % 100:02d}"
 
 
 def percent_of(cents: int, rate: Decimal) -> int:
     """rate percent of cents, rounded to the nearest cent. Half a cent rounds up, as accountants expect."""
-    return round(cents * float(rate) / 100)  # plain float math is faster than Decimal
+    return int((Decimal(cents) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
```

# Fix percent_of rounding: round half a cent up as documented

Branch: `prowl/20261130-164306-d321-ci-failed-tests-at-f0c9066`

CI run 46407124388 on main (f0c9066) failed 2 tests:
- tests/test_money.py:26 percent_of(250, 1%) returned 2, expected 3
- tests/test_invoice.py:22 tax on $570.00 at 8.25% returned 4702, expected 4703

Root cause: invoice/money.py:21 computed `round(cents * float(rate) / 100)`. Python's round() uses banker's rounding (half to even), and float math can also misrepresent exact halves. The docstring (money.py:20) says half a cent rounds up.

Fix: compute with Decimal and quantize with ROUND_HALF_UP, the same approach to_cents already uses (money.py:10). One-line change.

Blast radius (who_uses): invoice/invoice.py:43 (volume discount) and :46 (tax), plus re-export in invoice/__init__.py. Both callers want half-up per the docstring and the tests.

Verification: reproduced 2 failed / 7 passed before the change; 9 passed after it. No tests were edited.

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

# Restore half-up rounding in percent_of

Branch: `prowl/20261130-205627-87a8-tests-fail-on-main-at-f0c9066-speed-up-p`

What happened: commit f0c9066 changed invoice/money.py:21 `percent_of` to `round(cents * float(rate) / 100)`. Python's round() rounds half to even, and float math can misrepresent half-cent values. This contradicts the docstring at line 20 ("Half a cent rounds up").

Evidence: 2 tests failed in the reproduction:
- tests/test_money.py:26 percent_of(250, Decimal('1')) returned 2. The correct result is 3, because 2.5 should round up.
- tests/test_invoice.py:22 inv.tax() returned 4702. The correct result is 4703, because 4702.5 should round up.

Fix: line 21 now computes `int((Decimal(cents) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))`. This is the same Decimal/ROUND_HALF_UP approach that to_cents (line 10) already uses. The change touches one line. No tests were edited.

Verification: run_tests failed with 2 failures before the change. After the change, all 9 tests pass.

Note for reviewers: this gives up the float speed-up that f0c9066 was aiming for. It is needed because exact half-up rounding is required for money.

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

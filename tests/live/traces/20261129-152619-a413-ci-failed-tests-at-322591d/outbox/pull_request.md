# Restore half-up rounding in percent_of (fixes CI at 322591d)

Branch: `prowl/20261129-152619-a413-ci-failed-tests-at-322591d`

## What happened
CI run #46249754325 failed on main at 322591d ("Speed up percent_of"). Two tests failed, and I reproduced both locally:
- tests/test_invoice.py:22 `test_tax_is_charged_after_the_discount`: tax was 4702, expected 4703
- tests/test_money.py:26 `test_percent_rounds_half_a_cent_up`: percent_of(250, 1%) was 2, expected 3

## Root cause
invoice/money.py:21 was changed to `round(cents * float(rate) / 100)`. Python's `round()` rounds half to even, so 2.5 becomes 2 and 4702.5 becomes 4702. The function's docstring and the tests both require half a cent to round up. Float math can also add representation error on money values.

## Fix
Line 21 goes back to Decimal arithmetic with `quantize(Decimal("1"), rounding=ROUND_HALF_UP)`. This matches how `to_cents` already rounds in the same file. It is a one-line change and no tests were edited.

## Verification
- Before the change: 2 failed, 7 passed.
- After the change: 9 passed.

## Note for reviewers
An earlier prowl run today already opened a fix branch for this same commit (prowl/20261129-152532-4422-...). Please merge one of the two and close the other.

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

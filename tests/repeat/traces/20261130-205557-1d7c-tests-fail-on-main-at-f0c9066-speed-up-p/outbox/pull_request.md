# Restore half-up Decimal rounding in percent_of

Branch: `prowl/20261130-205557-1d7c-tests-fail-on-main-at-f0c9066-speed-up-p`

What happened: commit f0c9066 changed invoice/money.py:21 percent_of to `round(cents * float(rate) / 100)`. Python's round() uses banker's rounding (half to even) and float math adds representation error, so half-cent results no longer round up as the docstring (money.py:20) promises.

Evidence (reproduced with run_tests, 2 failed / 7 passed):
- tests/test_money.py:26 percent_of(250, Decimal('1')) returned 2, expected 3 (2.5 rounded to even).
- tests/test_invoice.py:22 Invoice tax on $570.00 at 8.25% returned 4702, expected 4703 (4702.5 rounded down).

Fix: compute in Decimal and quantize with ROUND_HALF_UP, matching to_cents (money.py:10):
`return int((Decimal(cents) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))`
One-line change, no tests edited. After the change run_tests: 9 passed.

Next for a human: the original change was a performance tweak; if percent_of speed matters, benchmark before reintroducing float math, since float cannot give exact half-up cent rounding.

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

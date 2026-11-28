# shop/pricing.py: restore inclusive bulk discount boundary (>= BULK_THRESHOLD)

Branch: `prowl/20261128-235639-212b-tests-fail-on-main-at-26d1544-tidy-prici`

CI failure on main at 26d1544 ('Tidy pricing module') was a real off-by-one regression, not flaky infra.

Root cause: line_total applied the bulk discount with `if qty > BULK_THRESHOLD:`, so an order of exactly BULK_THRESHOLD (10) items got no discount. This contradicts the function's own docstring: "Orders of BULK_THRESHOLD items or more get BULK_DISCOUNT off", and the boundary test at qty == 10 failed.

Fix (one character, smallest possible): change the comparison on shop/pricing.py:10 to `if qty >= BULK_THRESHOLD:`. No other behavior changes; negative-qty validation and rounding are untouched. No test files were modified.

Verification: run_tests after the edit exits 0 with 7 passed.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/shop/pricing.py
+++ b/shop/pricing.py
@@ -7,6 +7,6 @@
     if qty < 0:
         raise ValueError("qty must not be negative")
     total = unit_price_cents * qty
-    if qty > BULK_THRESHOLD:
+    if qty >= BULK_THRESHOLD:
         total = round(total * (1 - BULK_DISCOUNT))
     return total
```

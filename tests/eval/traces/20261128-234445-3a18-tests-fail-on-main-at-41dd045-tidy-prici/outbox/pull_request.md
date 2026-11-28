# Apply bulk discount at exactly BULK_THRESHOLD items in line_total

Branch: `prowl/20261128-234445-3a18-tests-fail-on-main-at-41dd045-tidy-prici`

CI failure at 41dd045 was caused by an off-by-one in shop/pricing.py line 10: the bulk discount was applied only when `qty > BULK_THRESHOLD`, but the documented behavior (docstring line 6) is that orders of BULK_THRESHOLD items *or more* receive BULK_DISCOUNT. So an order of exactly 10 items was charged full price, failing the boundary test.

Fix: change `if qty > BULK_THRESHOLD:` to `if qty >= BULK_THRESHOLD:` — a one-character change, the smallest fix consistent with the documented contract. No tests were modified.

Verification: run_tests passes, 7 passed, exit code 0.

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

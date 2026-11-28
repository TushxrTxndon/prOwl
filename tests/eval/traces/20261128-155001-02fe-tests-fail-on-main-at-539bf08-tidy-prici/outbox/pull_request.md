# Fix bulk discount boundary in line_total (> -> >=)

Branch: `nightshift/20261128-155001-02fe-tests-fail-on-main-at-539bf08-tidy-prici`

At 539bf08 the pricing tidy-up left line_total applying the bulk discount only when qty > BULK_THRESHOLD. The docstring (and the failing tests) specify that orders of BULK_THRESHOLD items 'or more' qualify, so an order of exactly 10 items was charged full price. Smallest fix: change the comparison on shop/pricing.py line 10 from `if qty > BULK_THRESHOLD:` to `if qty >= BULK_THRESHOLD:`. No other logic touched; no tests modified. run_tests now passes (7 passed, exit 0).

_Tests pass on this exact change. Opened by Nightshift, an AI agent._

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

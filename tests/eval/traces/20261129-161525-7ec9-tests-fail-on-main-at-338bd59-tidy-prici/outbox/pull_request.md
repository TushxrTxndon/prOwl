# Fix bulk discount boundary: apply at BULK_THRESHOLD items

Branch: `prowl/20261129-161525-7ec9-tests-fail-on-main-at-338bd59-tidy-prici`

CI failed at 338bd59 (Tidy pricing module): tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold expected line_total(1000, 10) == 9000 but got 10000.

Root cause: shop/pricing.py:10 used `qty > BULK_THRESHOLD`, so an order of exactly 10 items got no discount. The docstring (shop/pricing.py:6) and the test both say orders of BULK_THRESHOLD items or more get the discount.

Change: `qty > BULK_THRESHOLD` -> `qty >= BULK_THRESHOLD` (one line). Reproduced the failure before the edit (1 failed, 6 passed). After the edit, run_tests passed (7 passed).

Reviewer: please confirm the >= boundary is the intended business rule. The docstring and test agree on it, but the commit that changed it was labelled a tidy-up.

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

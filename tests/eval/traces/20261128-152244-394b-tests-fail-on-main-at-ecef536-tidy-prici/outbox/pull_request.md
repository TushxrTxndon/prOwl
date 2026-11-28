# Fix bulk discount boundary: apply at BULK_THRESHOLD items (>=)

Branch: `nightshift/20261128-152244-394b-tests-fail-on-main-at-ecef536-tidy-prici`

What happened: CI on main at ecef536 (Tidy pricing module) failed: tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold, `assert line_total(1000, 10) == 9000` got 10000. Reproduced locally with run_tests: 1 failed, 6 passed.

Root cause: shop/pricing.py:10 used `if qty > BULK_THRESHOLD:`, so an order of exactly BULK_THRESHOLD (10) items got no discount. The function's docstring (shop/pricing.py:6) says orders of BULK_THRESHOLD items 'or more' get the discount, and the test agrees.

Fix: one-character change at shop/pricing.py:10, `>` to `>=`. No tests were modified.

Verification: run_tests after the change: 7 passed.

Next step for a human: review and merge. It may be worth checking whether the 'Tidy pricing module' commit changed any other comparison by accident.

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

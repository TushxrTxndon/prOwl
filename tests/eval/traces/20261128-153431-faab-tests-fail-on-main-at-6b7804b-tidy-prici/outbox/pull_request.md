# Fix bulk discount boundary: apply at BULK_THRESHOLD items (>=)

Branch: `nightshift/20261128-153431-faab-tests-fail-on-main-at-6b7804b-tidy-prici`

What happened: CI failed on main at 6b7804b (Tidy pricing module). tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold: line_total(1000, 10) returned 10000, expected 9000.

Root cause: shop/pricing.py:10 used `if qty > BULK_THRESHOLD:` which excludes an order of exactly BULK_THRESHOLD (10) items. The function's docstring (shop/pricing.py:6) says orders of BULK_THRESHOLD items 'or more' get the discount, and the test agrees.

Fix: one-character change at shop/pricing.py:10, `>` -> `>=`. No tests were modified.

Verification: run_tests before the change: 1 failed, 6 passed (same failure as CI). After the change: 7 passed.

Next step for a human: review and merge; consider checking whether the 'Tidy pricing module' commit made other unintended behavior changes.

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

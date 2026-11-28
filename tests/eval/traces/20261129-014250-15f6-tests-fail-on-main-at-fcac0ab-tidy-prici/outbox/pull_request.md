# Fix bulk discount boundary: apply at BULK_THRESHOLD items

Branch: `prowl/20261129-014250-15f6-tests-fail-on-main-at-fcac0ab-tidy-prici`

CI failed on main at fcac0ab: tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold expected line_total(1000, 10) == 9000 but got 10000. The failure was reproduced locally (1 failed, 6 passed).

Root cause: shop/pricing.py:10 used `if qty > BULK_THRESHOLD:`, so an order of exactly BULK_THRESHOLD (10) items got no discount. The docstring at shop/pricing.py:6 says orders of BULK_THRESHOLD items "or more" get the discount, and the test agrees with it.

Fix: a one-character change on line 10, from `>` to `>=`. No tests were modified.

Verification: run_tests passes on the final workspace (7 passed).

Next step for a human: review and merge. It may also be worth checking what changed in the "Tidy pricing module" commit fcac0ab, since this boundary may have regressed there.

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

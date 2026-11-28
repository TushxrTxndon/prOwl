# Fix off-by-one in bulk discount threshold (shop/pricing.py)

Branch: `prowl/20261128-115954-6812-tests-fail-on-main-at-2530947-tidy-prici`

What happened: CI failed on main at 2530947 'Tidy pricing module'. tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold: line_total(1000, 10) returned 10000, expected 9000 (1 failed, 6 passed). Reproduced locally with run_tests.

Root cause: shop/pricing.py:10 used `if qty > BULK_THRESHOLD:`, so an order of exactly BULK_THRESHOLD (10) items got no discount. The function's docstring (shop/pricing.py:6) says 'Orders of BULK_THRESHOLD items or more get BULK_DISCOUNT off', and the test agrees.

Fix: changed the comparison to `if qty >= BULK_THRESHOLD:` (one-character change). No tests were modified.

Verification: run_tests passes on the final workspace (7 passed).

Next step for a human: review and merge; worth checking whether the 'tidy' commit changed any other comparisons.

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

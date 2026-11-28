# Fix bulk discount boundary: apply at BULK_THRESHOLD items (>=)

Branch: `nightshift/20261128-112815-0763-tests-fail-on-main-at-77075e4-tidy-prici`

CI failed on main at 77075e4 (Tidy pricing module): tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold, line_total(1000, 10) returned 10000, expected 9000. Reproduced locally (1 failed, 6 passed).

Root cause: shop/pricing.py:10 used `if qty > BULK_THRESHOLD:`, so an order of exactly 10 items got no discount. The docstring at shop/pricing.py:6 says orders of BULK_THRESHOLD items or more get the discount, and the test agrees.

Fix: changed the comparison to `if qty >= BULK_THRESHOLD:` (one-character change). No tests modified.

Verification: run_tests after the change: 7 passed.

Next step for a human: review and merge. It may be worth checking whether the 'Tidy' commit was meant to change behaviour at all.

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

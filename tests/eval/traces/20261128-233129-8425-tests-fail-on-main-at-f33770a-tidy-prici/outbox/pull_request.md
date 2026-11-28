# Fix bulk discount boundary: apply at BULK_THRESHOLD items

Branch: `prowl/20261128-233129-8425-tests-fail-on-main-at-f33770a-tidy-prici`

CI failure on main at f33770a (Tidy pricing module): tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold failed, with line_total(1000, 10) returning 10000 instead of 9000.

Root cause: shop/pricing.py:10 compared `qty > BULK_THRESHOLD`. The docstring at line 6 says orders of 'BULK_THRESHOLD items or more' get the discount, so an order of exactly 10 items was wrongly charged full price.

Fix: a one-character change to `qty >= BULK_THRESHOLD`. I did not touch any tests.

Verification: I reproduced the failure locally before the change (1 failed, 6 passed). After the change, run_tests passes (7 passed).

For reviewers: the commit was labelled as a tidy-up, but it appears to have changed the comparison. Please check that the rest of f33770a did not change any other behaviour.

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

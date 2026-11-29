# Restore line_total as alias of price_line to fix ImportError after rename

Branch: `prowl/20261129-161811-4a6c-tests-fail-on-main-at-20660f3-rename-lin`

What happened: commit 20660f3 renamed shop.pricing.line_total to price_line (shop/pricing.py:5), but callers still import the old name: shop/orders.py:3 and :13, and tests/test_pricing.py:3. Test collection failed with `ImportError: cannot import name 'line_total' from 'shop.pricing'` for tests/test_orders.py and tests/test_pricing.py (exit code 2, reproduced locally).

Fix: added a backward-compatible alias `line_total = price_line` at shop/pricing.py:15-16. The function behaviour is unchanged. Tests cannot be edited, and tests/test_pricing.py still imports line_total, so an alias is the smallest change that keeps both names working.

Verification: run_tests before the fix had 2 collection errors (exit 2). After the fix, 7 passed (exit 0). A repo-wide search found no other usages.

Next steps for a human: if the rename is meant to be complete, update shop/orders.py and tests/test_pricing.py to use price_line, then remove the alias.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/shop/pricing.py
+++ b/shop/pricing.py
@@ -10,3 +10,7 @@
     if qty >= BULK_THRESHOLD:
         total = round(total * (1 - BULK_DISCOUNT))
     return total
+
+
+# Backward-compatible alias for the old name (renamed in 20660f3).
+line_total = price_line
```

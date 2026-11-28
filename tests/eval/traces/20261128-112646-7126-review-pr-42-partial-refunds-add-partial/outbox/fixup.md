# Fix typos and trailing whitespace in Order.refund

Branch: `nightshift/20261128-112646-7126-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic only: corrected comment typos (substract->subtract, custmer->customer) and removed trailing whitespace on the self.paid line in shop/orders.py. No syntax tree change. Test suite result is unchanged: the only failure (test_bulk_discount_applies_at_threshold) is pre-existing and also fails on main.

_Proven behaviour-identical: every changed Python file parses to the same syntax tree, and no new test failures: the same 1 test(s) already fail on the PR's own code. Pushed by Nightshift, an AI agent._

```diff
--- a/shop/orders.py
+++ b/shop/orders.py
@@ -22,6 +22,6 @@
 
     def refund(self, amount: float) -> None:
         """Refund part or all of a paid order."""
-        # substract the refund from what the custmer paid
-        self.paid = self.paid - amount   
+        # subtract the refund from what the customer paid
+        self.paid = self.paid - amount
         self.status = "refunded"
```

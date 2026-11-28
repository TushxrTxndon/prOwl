# Fix comment typos and trailing whitespace in Order.refund

Branch: `nightshift/20261128-112509-30ca-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic only: corrected 'substract' to 'subtract' and 'custmer' to 'customer' in a comment (shop/orders.py:25) and removed trailing whitespace on line 26. No syntax tree change. Tests run after the edit: the same single failure as before (test_bulk_discount_applies_at_threshold in test_pricing, pre-existing on main), 6 pass.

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

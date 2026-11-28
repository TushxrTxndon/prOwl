# Fix comment typos and trailing whitespace in Order.refund

Branch: `prowl/20261128-120028-2273-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic-only changes to shop/orders.py in PR #42: corrects 'substract' -> 'subtract' and 'custmer' -> 'customer' in the comment at line 25, and removes trailing whitespace at line 26. No change to the syntax tree. Test results are identical before and after (6 passed, 1 failed); the one failure, tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold, already fails on the PR and is unrelated to this change.

_Proven behaviour-identical: every changed Python file parses to the same syntax tree, and no new test failures: the same 1 test(s) already fail on the PR's own code. Pushed by prOwl, an AI agent._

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

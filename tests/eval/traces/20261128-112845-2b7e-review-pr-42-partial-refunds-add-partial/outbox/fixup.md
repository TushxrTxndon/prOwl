# Tidy comment typos and trailing whitespace in Order.refund

Branch: `nightshift/20261128-112845-2b7e-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic only, no change to behaviour: fixes the typos 'substract' and 'custmer' in the comment at shop/orders.py:25 and removes trailing whitespace at shop/orders.py:26. The syntax tree is unchanged. The test suite gives the same result as on the PR head: 6 passed and 1 failed. The failing test is tests/test_pricing.py:12, a bug that already exists in shop/pricing.py and is not related to this PR.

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

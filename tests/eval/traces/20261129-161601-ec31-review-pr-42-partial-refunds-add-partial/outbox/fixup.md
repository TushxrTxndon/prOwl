# Tidy comment typos and trailing whitespace in Order.refund

Branch: `prowl/20261129-161601-ec31-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic only, no change to behaviour: fixes 'substract' -> 'subtract' and 'custmer' -> 'customer' in the comment at shop/orders.py:25, and removes trailing whitespace at shop/orders.py:26. The syntax tree is unchanged. run_tests on this workspace has 1 failure, tests/test_pricing.py::test_bulk_discount_applies_at_threshold. That failure also happens on the PR head and the merge base (compare_tests: 0 new failure IDs), so this fixup did not cause it.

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

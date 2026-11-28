# Fix comment typos and trailing whitespace in Order.refund

Branch: `prowl/20261129-014326-17c5-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic only, with no change to the syntax tree. shop/orders.py:25 now reads 'subtract' and 'customer' instead of 'substract' and 'custmer'. shop/orders.py:26 has its trailing whitespace removed. The test run after the edit has 6 passed and 1 failed. The failure is tests/test_pricing.py::test_bulk_discount_applies_at_threshold, which also fails on the merge base and on the PR head, so this change did not cause it.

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

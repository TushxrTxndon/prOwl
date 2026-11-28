# Tidy comment typos and trailing whitespace in Order.refund

Branch: `prowl/20261128-233210-d4e5-review-pr-42-partial-refunds-add-partial-fixup`, on top of the pull request's code.

Cosmetic-only changes on top of PR #42 in shop/orders.py: fixed the comment typos 'substract' -> 'subtract' and 'custmer' -> 'customer' (line 25) and removed trailing whitespace (line 26). The syntax tree is unchanged. One test fails before and after this change: tests/test_pricing.py::test_bulk_discount_applies_at_threshold (line_total(1000, 10) returns 10000, expected 9000). It is in the pricing module, not touched by this PR, and matches the known breakage on main at f33770a.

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

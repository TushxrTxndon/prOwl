# Fix comment typos and trailing whitespace in Invoice.refund

Branch: `prowl/20261129-152707-7136-review-pr-1-add-partial-refunds-fixup`, on top of the pull request's code.

Comment-only tidy-up at invoice/invoice.py:57. Changes 'custmer' to 'customer' and 'payed' to 'paid', and removes a trailing space. The Python syntax tree is unchanged. After the edit, run_tests shows the same 2 failures that compare_tests already found on the merge base (half-cent rounding in tests/test_invoice.py:22 and tests/test_money.py:26). The other 8 tests pass.

_Proven behaviour-identical: every changed Python file parses to the same syntax tree, and no new test failures: the same 2 test(s) already fail on the PR's own code. Pushed by prOwl, an AI agent._

```diff
--- a/invoice/invoice.py
+++ b/invoice/invoice.py
@@ -54,7 +54,7 @@
         self.paid_cents += cents
 
     def refund(self, cents: int) -> None:
-        # give money back to the custmer once the invoice is payed 
+        # give money back to the customer once the invoice is paid
         self.paid_cents -= cents
 
     @property
```

# Fix IndexedSet.update with multiple iterables (chain(*others))

Branch: `prowl/20261130-213149-fbe9-tests-fail-on-main-at-877b77d-add-regres`

CI failed at 877b77d: 4 tests in tests/test_setutils.py failed (test_indexed_set_update_multiple_iterables[list/tuple/iter] and test_indexed_set_update_multiple_iterables_with_tuple_items).

Root cause: boltons/setutils.py:366 in IndexedSet.update used `chain(others)`, which iterates over the tuple of argument iterables, so each iterable was added as one element. Lists raised `TypeError: unhashable type: 'list'` (setutils.py:252), and tuples or iterators were stored as single items, e.g. `[1, (2, 1, 3), (), (3, 4, 2)]`.

Fix: one-line change to `chain(*others)`, which flattens the iterables. The single-iterable path is unchanged.

Verification: run_tests failed with 4 failed, 496 passed before the change, and passed with 500 passed after it. No tests were modified.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/setutils.py
+++ b/boltons/setutils.py
@@ -363,7 +363,7 @@
         elif len(others) == 1:
             other = others[0]
         else:
-            other = chain(others)
+            other = chain(*others)
         for o in other:
             self.add(o)
 
```

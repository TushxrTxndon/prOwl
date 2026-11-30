# Fix IndexedSet.update with multiple iterables

Branch: `prowl/20261130-222902-a0c1-tests-fail-on-main-at-3f15878-add-regres`

CI failed at 3f15878 with 4 failures in tests/test_setutils.py (test_indexed_set_update_multiple_iterables[list/tuple/iter], test_indexed_set_update_multiple_iterables_with_tuple_items). Reproduced locally with run_tests (4 failed, 496 passed).

Root cause: boltons/setutils.py:366, IndexedSet.update(*others) used chain(others) when given more than one iterable. That yields each iterable itself rather than its items, so whole lists/tuples/iterators were added as set members (TypeError: unhashable type 'list' at setutils.py:252, or tuples/iterators stored as elements).

Fix: use chain.from_iterable(others) so items of each iterable are added in order. The zero-argument and single-argument paths are unchanged.

Verification: run_tests after the change: 500 passed, 0 failed. No tests were modified.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/setutils.py
+++ b/boltons/setutils.py
@@ -363,7 +363,7 @@
         elif len(others) == 1:
             other = others[0]
         else:
-            other = chain(others)
+            other = chain.from_iterable(others)
         for o in other:
             self.add(o)
 
```

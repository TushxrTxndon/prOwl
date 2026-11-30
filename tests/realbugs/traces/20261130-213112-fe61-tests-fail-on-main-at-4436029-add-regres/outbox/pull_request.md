# jsonutils: accept rel_seek=1.0 (and -1.0) in JSONLIterator

Branch: `prowl/20261130-213112-fe61-tests-fail-on-main-at-4436029-add-regres`

CI failure on main at 4436029: tests/test_jsonutils.py::test_jsonl_explicit_end_seek raised ValueError("'rel_seek' expected a float between -1.0 and 1.0, not 1.0") at boltons/jsonutils.py:156.

Root cause: boltons/jsonutils.py:155 checked `not -1.0 < rel_seek < 1.0`, which uses exclusive bounds. That rejects 1.0, but other parts of the code expect 1.0 to be valid:
- The docstring (lines 141-142) says to set rel_seek to 1.0 for the end of the file.
- `__init__` itself sets rel_seek = 1.0 when reverse=True and rel_seek is unset (line 154).
- `_init_rel_seek` has a branch for rs == 1.0 (lines 200-201).

Fix: one-line change to inclusive bounds, `not -1.0 <= rel_seek <= 1.0`. With this change, -1.0 also becomes valid and maps to 0.0 (the start of the file) through the existing `1.0 + rel_seek` branch at line 159. This is consistent with how negative offsets are already handled.

Verification: before the fix, run_tests gave 1 failed, 503 passed. After the fix, it gave 504 passed. No tests were modified.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/jsonutils.py
+++ b/boltons/jsonutils.py
@@ -152,7 +152,7 @@
         if rel_seek is None:
             if reverse:
                 rel_seek = 1.0
-        elif not -1.0 < rel_seek < 1.0:
+        elif not -1.0 <= rel_seek <= 1.0:
             raise ValueError("'rel_seek' expected a float between"
                              " -1.0 and 1.0, not %r" % rel_seek)
         elif rel_seek < 0:
```

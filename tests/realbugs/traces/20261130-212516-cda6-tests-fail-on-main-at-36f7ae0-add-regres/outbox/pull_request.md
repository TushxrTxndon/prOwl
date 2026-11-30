# excutils: default ExceptionCauseMixin.full_trace to None

Branch: `prowl/20261130-212516-cda6-tests-fail-on-main-at-36f7ae0-add-regres`

CI failure on main at 36f7ae0: tests/test_excutils.py::test_cause_str_outside_handler failed with AttributeError: 'MyErr' object has no attribute 'full_trace' (boltons/excutils.py:127, reached via __str__ at line 146). I reproduced it locally: 1 failed, 609 passed.

Root cause: ExceptionCauseMixin.__new__ sets full_trace only in two cases: when the cause already has a full_trace, or when the exception is built inside an except handler whose current exception is the cause. If you wrap an exception outside a handler, __new__ returns early at line 90 and full_trace is never set. _get_trace_str then reads self.full_trace and raises.

Fix: add a class-level default `full_trace = None` next to the existing `cause = None` default. That attribute is the only change. With no trace, _get_trace_str returns '' and __str__ falls back to _get_exc_str, which gives 'ValueError: inner' as the test expects. Both paths that set a traced full_trace work as before.

Verification: run_tests passes on the final workspace (610 passed, 20 subtests passed). No test files were changed.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/excutils.py
+++ b/boltons/excutils.py
@@ -62,6 +62,7 @@
     """
 
     cause = None
+    full_trace = None
 
     def __new__(cls, *args, **kw):
         cause = None
```

# excutils: default ExceptionCauseMixin.full_trace to None

Branch: `prowl/20261130-222351-f303-tests-fail-on-main-at-3e96edd-add-regres`

What happened: CI on 3e96edd fails tests/test_excutils.py::test_cause_str_outside_handler with AttributeError: 'MyErr' object has no attribute 'full_trace' (boltons/excutils.py:127). The failure reproduces locally with run_tests.

Root cause: ExceptionCauseMixin.__new__ sets ret.full_trace only when the cause already has a full_trace (:80-85) or when an exception is being handled (:97). If the wrapper is built with a cause outside an except block, sys.exc_info() is empty and __new__ returns early at :90. full_trace is never set, so _get_trace_str() (:127) raises when str() is called. The class only gave a default for `cause` (:64).

Fix: added a class-level default `full_trace = None` next to `cause = None`. With no trace, _get_trace_str returns '' and __str__ falls back to the 'caused by' message. This is the intended behaviour, and it is what the new regression test expects. No other logic changed.

Verification: run_tests before the change gave 1 failed and 609 passed. After the change it gave 610 passed and 20 subtests passed.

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

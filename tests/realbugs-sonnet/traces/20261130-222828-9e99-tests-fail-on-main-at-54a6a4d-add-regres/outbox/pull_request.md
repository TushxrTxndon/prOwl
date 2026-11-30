# jsonutils: accept rel_seek=1.0 and -1.0 in JSONLIterator

Branch: `prowl/20261130-222828-9e99-tests-fail-on-main-at-54a6a4d-add-regres`

What happened: CI on main (54a6a4d) failed in tests/test_jsonutils.py::test_jsonl_explicit_end_seek. The constructor raised `ValueError: 'rel_seek' expected a float between -1.0 and 1.0, not 1.0` at boltons/jsonutils.py:156. I reproduced this with run_tests: 1 failed, 503 passed.

Root cause: the bounds check at boltons/jsonutils.py:155 was `not -1.0 < rel_seek < 1.0`, which excludes both endpoints. That is inconsistent with the rest of the module:
- The docstring (L140-142) says 1.0 means the end of the file.
- With reverse=True and no rel_seek, the code sets rel_seek = 1.0 itself (L154).
- _init_rel_seek handles rs == 1.0 explicitly (L200).
- -1.0 is mapped to 0.0 at L159, and 0.0 is handled at L195.
So an explicit 1.0 (or -1.0) should be valid input.

Fix: a one-line change to inclusive bounds, `not -1.0 <= rel_seek <= 1.0`. No other behaviour changes.

Verification: run_tests after the change gives 504 passed, 0 failed.

Blast radius: the change only affects the validation of explicitly passed rel_seek values of exactly 1.0 or -1.0. Both already map onto code paths the module supports. A reviewer should just confirm that accepting -1.0 (which seeks to the start) is the intended behaviour.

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

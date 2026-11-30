# Fix SpooledStringIO.readline(0) to return empty string

Branch: `prowl/20261130-222936-4ade-tests-fail-on-main-at-fa52acd-add-regres`

CI failure: tests/test_ioutils.py:385 TestSpooledStringIO::test_readline_zero_length failed for both rolled=False and rolled=True: readline(0) returned 'a\n' instead of ''.

Root cause: boltons/ioutils.py SpooledStringIO.readline (line 462) passed length straight to EncodedFile.readline, which treats 0 as 'no limit' and returns the whole line. The io.TextIOBase contract (and StringIO) returns '' for readline(0).

Fix: return '' early when length == 0 (boltons/ioutils.py:464-465). No position change is needed because nothing is consumed.

Verification: run_tests failed before the change (2 subtests failed, 621 passed) and passes after (621 passed, 22 subtests passed). No tests were modified.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/ioutils.py
+++ b/boltons/ioutils.py
@@ -461,6 +461,8 @@
 
     def readline(self, length=None):
         self._checkClosed()
+        if length == 0:
+            return ''
         ret = self.buffer.readline(length).decode('utf-8')
         self._tell = self.tell() + len(ret)
         return ret
```

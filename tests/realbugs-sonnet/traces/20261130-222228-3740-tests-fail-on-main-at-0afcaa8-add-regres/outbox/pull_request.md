# Fix SpooledStringIO.readline(0) returning a full line

Branch: `prowl/20261130-222228-3740-tests-fail-on-main-at-0afcaa8-add-regres`

What happened: tests/test_ioutils.py:385 test_readline_zero_length failed on main at 0afcaa8 for both rolled=False and rolled=True. The error was AssertionError: 'a\n' != ''.

Root cause: SpooledStringIO.readline (boltons/ioutils.py:462) passed length straight to codecs.EncodedFile.readline. That function treats a size of 0 as falsy, meaning no limit, so readline(0) returned the whole line instead of ''.

Fix: boltons/ioutils.py:464-465 now returns '' early when length == 0, before reading from the buffer. This matches io semantics, and _tell is left unchanged because nothing is consumed. No other behaviour changes.

Verification: before the fix, run_tests gave '2 failed, 621 passed, 20 subtests passed' (2 SUBFAILED). After the fix it gives '621 passed, 22 subtests passed', exit code 0.

Next step for a human: review and merge. You may also want to check whether SpooledBytesIO.readline (ioutils.py:313) has a similar edge case. It is not covered by the failing test, so it was not changed.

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

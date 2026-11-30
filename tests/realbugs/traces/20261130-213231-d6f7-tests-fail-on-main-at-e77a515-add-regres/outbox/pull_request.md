# Fix SpooledStringIO.readline(0) returning a full line instead of ''

Branch: `prowl/20261130-213231-d6f7-tests-fail-on-main-at-e77a515-add-regres`

What happened: CI failed on main at e77a515, which added upstream regression tests. tests/test_ioutils.py:385 test_readline_zero_length failed in both of its subtests (rolled=False and rolled=True). SpooledStringIO.readline(0) returned 'a\n' instead of ''. The failure reproduced locally: 2 failed, 621 passed.

Root cause: boltons/ioutils.py SpooledStringIO.readline passed `length` straight to the codecs EncodedFile buffer. codecs.StreamReader.readline uses `size or 72` internally, so size=0 is treated as 'no limit' and a whole line comes back. io.IOBase.readline(0) returns an empty string.

Fix: boltons/ioutils.py:464-466. When length == 0, readline now returns '' immediately. The buffer position and _tell are not changed, which matches io semantics. No other behaviour changes. SpooledBytesIO already behaves correctly because BytesIO and TemporaryFile handle readline(0) properly.

Verification: run_tests passes on the final workspace: 621 passed, 22 subtests passed. No tests were edited.

Follow-up for a human: SpooledStringIO.readline(n) for n > 0 counts its limit in bytes, not characters, because it is passed to the byte-level codec reader. This is a separate pre-existing issue and is not covered by current tests.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/ioutils.py
+++ b/boltons/ioutils.py
@@ -461,6 +461,9 @@
 
     def readline(self, length=None):
         self._checkClosed()
+        if length == 0:
+            # codecs.StreamReader.readline treats size=0 as unbounded
+            return ''
         ret = self.buffer.readline(length).decode('utf-8')
         self._tell = self.tell() + len(ret)
         return ret
```

# socketutils: handle zero-size recv_size and propagate read_ns timeout

Branch: `prowl/20261130-212815-4c1a-tests-fail-on-main-at-c07a77a-add-regres`

CI failed on main at c07a77a (Add regression tests from upstream 6e0ab7b). The new regression tests failed with 2 failures, and a re-run reproduced them.

Root cause, in boltons/socketutils.py:
1. BufferedSocket.recv_size(size) with size <= 0 still read from the socket. It waited for data, or raised ConnectionClosed or Timeout, when it should return b''. A zero-length netstring ('0:,') hits this path.
2. NetstringSocket.read_ns accepted a timeout argument but only passed it to recv_until. recv_size and the trailing recv(1) used the BufferedSocket default timeout instead.

Changes (2 small edits):
- recv_size: return b'' early when size <= 0, after the timeout is resolved (socketutils.py:384-385).
- read_ns: pass timeout=timeout to self.bsock.recv_size(...) and self.bsock.recv(1, ...) (socketutils.py:695-696).

Verification: run_tests before the change failed with exit code 1 and 2 failures. After the change, run_tests passed with 573 passed and 20 subtests passed. No tests were modified.

Suggested next step for a reviewer: confirm the early return for negative sizes is acceptable. read_ns cannot produce a negative size via int() on the '-' prefix unless one is sent, and with this change such a size now yields an empty payload followed by the trailing-comma check.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/socketutils.py
+++ b/boltons/socketutils.py
@@ -381,6 +381,8 @@
         with self._recv_lock:
             if timeout is _UNSET:
                 timeout = self.timeout
+            if size <= 0:
+                return b''
             chunks = []
             total_bytes = 0
             try:
@@ -690,8 +692,8 @@
 
         if size > maxsize:
             raise NetstringMessageTooLong(size, maxsize)
-        payload = self.bsock.recv_size(size)
-        if self.bsock.recv(1) != b',':
+        payload = self.bsock.recv_size(size, timeout=timeout)
+        if self.bsock.recv(1, timeout=timeout) != b',':
             raise NetstringProtocolError("expected trailing ',' after message")
 
         return payload
```

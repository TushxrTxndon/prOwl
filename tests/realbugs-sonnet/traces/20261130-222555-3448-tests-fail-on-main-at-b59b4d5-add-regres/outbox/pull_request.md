# socketutils: handle zero-size recv_size and apply read_ns timeout to payload

Branch: `prowl/20261130-222555-3448-tests-fail-on-main-at-b59b4d5-add-regres`

CI on main at b59b4d5 failed with 2 tests, and a run in the sandbox reproduced both failures: test_recv_size_zero and test_netstring_read_ns_timeout_covers_payload.

Root cause:
1. BufferedSocket.recv_size(0) did not return early. When the buffer was empty it called sock.recv(), which then waited until the timeout or until the connection closed, instead of returning b''. Fix: return b'' right away when size == 0 (boltons/socketutils.py:384-385).
2. NetstringSocket.read_ns used the caller's timeout only for the size prefix (recv_until). The payload read (recv_size) and the trailing ',' read (recv) fell back to the BufferedSocket default timeout, so a per-call timeout did not cover the payload. Fix: pass timeout=timeout to both calls (boltons/socketutils.py:697-698).

Verification: the full suite failed before the edits (2 failed). After the edits it passes (573 passed, 20 subtests passed). No test files were changed.

Next step: a human should review and merge.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/socketutils.py
+++ b/boltons/socketutils.py
@@ -381,6 +381,8 @@
         with self._recv_lock:
             if timeout is _UNSET:
                 timeout = self.timeout
+            if size == 0:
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

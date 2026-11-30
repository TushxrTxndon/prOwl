# tableutils: fix Table headers, width reset and to_html metadata placement

Branch: `prowl/20261130-212555-7f95-tests-fail-on-main-at-92d0c4c-add-regres`

CI on main at 92d0c4c failed 3 tests in tests/test_tableutils.py (regression tests imported from upstream 76e9209). Reproduced with run_tests (exit 1).

Root causes and fixes, all in boltons/tableutils.py:
1. Table.__init__ (line 268): headers given as an iterator/tuple were stored as-is. Now `self.headers = list(headers or [])` (upstream #561).
2. Table.extend: width was computed once and never updated, so a headerless table extended with a wider row was not padded correctly. Now `self._set_width(reset=not self.headers)` recomputes the width for headerless tables (upstream #497).
3. Table.to_html: with with_metadata='bottom', the metadata table was emitted inside the main <table>. The closing </table> is now appended (lines 488-489) before the bottom metadata block (lines 491-493) (upstream #558).

Verification: run_tests after the change: 608 passed, 20 subtests passed. No tests were edited.

Reviewer note: change 2 alters width behaviour for headerless tables on extend; please confirm it matches the intended upstream semantics.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/tableutils.py
+++ b/boltons/tableutils.py
@@ -265,7 +265,7 @@
             headers = []
             if data:
                 headers, data = list(data[0]), islice(data, 1, None)
-        self.headers = headers or []
+        self.headers = list(headers or [])
         self.metadata = metadata or {}
         self._data = []
         self._width = 0
@@ -279,7 +279,7 @@
         if not data:
             return
         self._data.extend(data)
-        self._set_width()
+        self._set_width(reset=not self.headers)
         self._fill()
 
     def _set_width(self, reset=False):
@@ -485,12 +485,12 @@
         else:
             raise ValueError("expected one of 'auto', 'vertical', or"
                              " 'horizontal', not %r" % orientation)
+        if wrapped:
+            lines.append(self._html_table_tag_close)
+
         if with_metadata and self.metadata and with_metadata == 'bottom':
             lines.append('<br />')
             lines.append(metadata_html)
-
-        if wrapped:
-            lines.append(self._html_table_tag_close)
         sep = '\n' if with_newlines else ''
         return sep.join(lines)
 
```

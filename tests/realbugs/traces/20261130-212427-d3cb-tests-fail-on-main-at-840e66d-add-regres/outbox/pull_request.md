# fileutils.rotate_file: drop oldest backup before shifting, not after

Branch: `prowl/20261130-212427-d3cb-tests-fail-on-main-at-840e66d-add-regres`

CI failed in 3 tests in tests/test_fileutils.py: test_rotate_file_full_rotation, test_rotate_file_full_rotation_no_ext, test_rotate_file_keep_one. The failure showed up again on a re-run, so it is deterministic.

Root cause: in boltons/fileutils.py rotate_file, the oldest slot (kept_names[-1]) was removed after the rename loop. By that time the loop had already shifted the previous backup into that slot. So the function deleted the backup it had just moved. Evidence: with keep=5, test_file.5.txt was missing (FileNotFoundError, tests/test_fileutils.py:154). With keep=1, no files were left at all (assert [] == ['log.1.txt'], tests/test_fileutils.py:182).

Fix: move the `if os.path.exists(kept_names[-1]): os.remove(kept_names[-1])` block so it runs before the rename loop (now boltons/fileutils.py:721-722). The file that falls past *keep* is dropped first, and then the remaining files shift up into the free slots. No other logic changed and no tests were edited.

Verification: run_tests before the change gave 3 failed, 615 passed. After the change it gave 618 passed, 20 subtests passed.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/fileutils.py
+++ b/boltons/fileutils.py
@@ -718,13 +718,13 @@
         else:
             kept_names.append(f'{fn_root}.{i}')
 
+    if os.path.exists(kept_names[-1]):
+        os.remove(kept_names[-1])
+
     fns = [filename] + kept_names
     for orig_name, kept_name in reversed(list(zip(fns, fns[1:]))):
         if not os.path.exists(orig_name):
             continue
         os.rename(orig_name, kept_name)
 
-    if os.path.exists(kept_names[-1]):
-        os.remove(kept_names[-1])
-
     return
```

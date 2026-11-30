# statsutils: avoid ZeroDivisionError in histogram bins when IQR is zero

Branch: `prowl/20261130-213026-2474-tests-fail-on-main-at-4c9ff61-add-regres`

What happened: CI on main at 4c9ff61 fails in tests/test_statsutils.py::test_histogram_zero_interquartile_range with ZeroDivisionError at boltons/statsutils.py:564. A re-run also failed, so the failure is not flaky.

Root cause: Stats._get_bin_bounds uses the Freedman-Diaconis rule when there are 4 or more data points and no bin count is given. That rule sets dx = 2*IQR/n^(1/3). When the interquartile range is 0, dx is 0 and (max - min)/dx raises. Two inputs trigger this: constant data ([5]*10) and data that is mostly one value with an outlier ([0]*10 + [100]).

Fix: in the Freedman branch, when dx is 0, fall back to a single bin starting at min_data. Otherwise the original logic runs unchanged. The explicit-count and fewer-than-4-points branches are not touched. The result matches what the test expects: [(min(data), len(data))].

Verification: run_tests before the change gave 1 failed, 505 passed. After the change it gave 506 passed. No test files were changed.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/statsutils.py
+++ b/boltons/statsutils.py
@@ -561,9 +561,13 @@
             # freedman algorithm for fixed-width bin selection
             q25, q75 = self.get_quantile(0.25), self.get_quantile(0.75)
             dx = 2 * (q75 - q25) / (len_data ** (1 / 3.0))
-            bin_count = max(1, int(ceil((max_data - min_data) / dx)))
-            bins = [min_data + (dx * i) for i in range(bin_count + 1)]
-            bins = [b for b in bins if b < max_data]
+            if not dx:
+                # zero interquartile range: fall back to a single bin
+                bins = [min_data]
+            else:
+                bin_count = max(1, int(ceil((max_data - min_data) / dx)))
+                bins = [min_data + (dx * i) for i in range(bin_count + 1)]
+                bins = [b for b in bins if b < max_data]
         else:
             dx = (max_data - min_data) / float(count)
             bins = [min_data + (dx * i) for i in range(count)]
```

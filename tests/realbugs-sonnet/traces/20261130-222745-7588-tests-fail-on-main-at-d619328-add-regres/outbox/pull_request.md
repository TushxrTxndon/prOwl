# statsutils: avoid ZeroDivisionError in histogram bins when interquartile range is zero

Branch: `prowl/20261130-222745-7588-tests-fail-on-main-at-d619328-add-regres`

What happened: CI on main at d619328 fails in tests/test_statsutils.py::test_histogram_zero_interquartile_range with `ZeroDivisionError: float division by zero` at boltons/statsutils.py:564. The failure repeats on every run, so it is not flaky.

Root cause: Stats._get_bin_bounds() uses Freedman's rule when there are at least 4 data points and no bin count is given. The bin width is dx = 2*(q75 - q25)/n^(1/3). If the interquartile range is zero, dx is 0. That happens when all values are equal ([5]*10) or when most values are identical ([0]*10 + [100]). The next line divides by dx: (max_data - min_data) / dx.

Fix (boltons/statsutils.py, Freedman branch): if dx == 0, fall back to a single bin starting at min_data. Otherwise the original code runs unchanged. The other branches (fewer than 4 points, or an explicit count) are not touched. The result matches the test's expectation: get_histogram_counts() returns [(float(min(data)), len(data))], and format_histogram() works.

Verification: before the change, run_tests gave 1 failed, 505 passed. After the change, it gives 506 passed. No tests were modified.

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
+            if dx == 0:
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

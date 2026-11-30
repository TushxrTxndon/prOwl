# statsutils: avoid ZeroDivisionError in pearson_type when c0 == 0

Branch: `prowl/20261130-222700-6512-tests-fail-on-main-at-fda366c-add-regres`

What happened: CI failed on main at fda366c. The failing test is tests/test_statsutils.py::test_pearson_type_zero_denominator, which raised ZeroDivisionError at boltons/statsutils.py:469 (`k = c1 ** 2 / (4 * c0 * c2)`). I reproduced it locally: 1 failed, 511 passed.

Root cause: Stats._calc_pearson_type already guards c1 == 0 and c2 == 0, but it does not guard c0 == 0. With skewness=2.0 and kurtosis=3.0, beta1=4 and beta2=3, so c0 = 4*3 - 3*4 = 0. The denominator is then zero. The new regression test expects type 1 (Beta) for this case.

Fix: I added one branch, `elif round(c0, precision) == 0: return 1`, before k is computed. It uses the same rounding as the existing c1 and c2 guards. No other paths change, and I did not modify any tests.

Verification: run_tests passes on the final workspace (512 passed).

Next step for a human: confirm that classifying c0 == 0 as Pearson type 1 is the intended statistical convention. The added test asserts it.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/statsutils.py
+++ b/boltons/statsutils.py
@@ -465,6 +465,8 @@
                     return 7
         elif round(c2, precision) == 0:
             return 3  # Gamma
+        elif round(c0, precision) == 0:
+            return 1  # Beta (k diverges; avoid division by zero)
         else:
             k = c1 ** 2 / (4 * c0 * c2)
             if k < 0:
```

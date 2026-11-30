# statsutils: avoid ZeroDivisionError in pearson_type when c0 == 0

Branch: `prowl/20261130-212932-68aa-tests-fail-on-main-at-8e7ed9c-add-regres`

What happened: CI on main at 8e7ed9c fails one test, tests/test_statsutils.py::test_pearson_type_zero_denominator. It also failed on a re-run, so it is not flaky. I reproduced it locally: 1 failed, 511 passed.

Root cause: In Stats._calc_pearson_type (boltons/statsutils.py), k = c1 ** 2 / (4 * c0 * c2) is computed without checking c0. The function already guards c1 == 0 and c2 == 0. With skewness=2 and kurtosis=3, c0 = 4*3 - 3*4 = 0 while c1 = 12 and c2 = -12, so the division raises ZeroDivisionError at statsutils.py:469.

Fix: I added one branch before the k computation, using the same rounding as the existing guards:
    elif round(c0, precision) == 0:
        return 1  # Beta
This returns type 1 (Beta), which is what the new regression test expects for (2.0, 3.0). No other behaviour changes, because this branch only catches inputs that previously crashed.

Verification: run_tests before the change gave 1 failed, 511 passed. After the change, 512 passed.

For a reviewer: please confirm that Type 1 is the intended classification on the c0 == 0 boundary (k goes to infinity there). The upstream regression test (73e22c9) encodes that expectation.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/statsutils.py
+++ b/boltons/statsutils.py
@@ -465,6 +465,8 @@
                     return 7
         elif round(c2, precision) == 0:
             return 3  # Gamma
+        elif round(c0, precision) == 0:
+            return 1  # Beta (k would divide by zero)
         else:
             k = c1 ** 2 / (4 * c0 * c2)
             if k < 0:
```

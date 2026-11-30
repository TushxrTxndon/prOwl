# mathutils.Bits: reject negative length, clamp right-shift width at 0

Branch: `prowl/20261130-212700-09b0-tests-fail-on-main-at-40fd75b-add-regres`

CI on main at 40fd75b failed with 2 failed / 579 passed (failed again on re-run, so not flaky). Both failures come from the regression tests added in that commit.

- tests/test_mathutils.py:151 test_bits_negative_len: `Bits(0, -1)` did not raise ValueError. `Bits.__init__` never checked for a negative `len_`. `0 >= 2 ** -1` is False, so the object was built with len = -1.
- tests/test_mathutils.py:157 test_bits_rshift_past_width: `Bits('101') >> 4` built a Bits with len = -1. `len()` on it then raised `ValueError: __len__() should return >= 0`. The cause is `__rshift__`, which passed `self.len - other` without a lower bound.

Changes in boltons/mathutils.py:
1. `__init__` (lines 164-165): raise `ValueError('Bits cannot have negative length: ...')` when `len_ < 0`.
2. `__rshift__` (line 204): new length is `max(0, self.len - other)`, so shifting past the width gives an empty Bits (len 0, value 0). This is what the test expects.

No tests were edited. Test run after the change: 581 passed, 20 subtests passed.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/mathutils.py
+++ b/boltons/mathutils.py
@@ -161,6 +161,8 @@
             raise ValueError('Bits cannot represent negative values')
         if len_ is None:
             len_ = len(f'{val:b}')
+        if len_ < 0:
+            raise ValueError(f'Bits cannot have negative length: {len_}')
         if val >= 2 ** len_:
             raise ValueError(f'value {val} cannot be represented with {len_} bits')
         self.val = val  # data is stored internally as integer
@@ -199,7 +201,7 @@
         return Bits(self.val << other, self.len + other)
 
     def __rshift__(self, other):
-        return Bits(self.val >> other, self.len - other)
+        return Bits(self.val >> other, max(0, self.len - other))
 
     def __hash__(self):
         return hash(self.val)
```

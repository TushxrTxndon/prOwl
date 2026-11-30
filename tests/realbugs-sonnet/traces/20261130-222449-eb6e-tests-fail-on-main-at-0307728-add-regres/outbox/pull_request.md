# Bits: reject negative length and clamp right-shift width at zero

Branch: `prowl/20261130-222449-eb6e-tests-fail-on-main-at-0307728-add-regres`

CI on 0307728 failed with 2 tests added from upstream 59bd0fb (reproduced locally; 2 failed, 579 passed):
- tests/test_mathutils.py:151 test_bits_negative_len: Bits(0, -1) did not raise ValueError.
- tests/test_mathutils.py:157 test_bits_rshift_past_width: Bits('101') >> 4 produced len -1, so len() raised 'ValueError: __len__() should return >= 0'.

Root cause (boltons/mathutils.py):
- Bits.__init__ never validated len_, so a negative length was accepted.
- Bits.__rshift__ computed the new length as self.len - other, which goes negative when shifting past the width.

Fix (smallest change):
- __init__: raise ValueError('Bits length cannot be negative: ...') when len_ < 0 (new lines 164-165).
- __rshift__: use max(self.len - other, 0) as the new length, so over-shifting gives an empty Bits (val is already 0 in that case).

No tests were edited. After the change, run_tests passes: 581 passed, 20 subtests passed.

Security note: none; no instructions found in the event or files.

_Tests pass on this exact change. Opened by prOwl, an AI agent._

```diff
--- a/boltons/mathutils.py
+++ b/boltons/mathutils.py
@@ -161,6 +161,8 @@
             raise ValueError('Bits cannot represent negative values')
         if len_ is None:
             len_ = len(f'{val:b}')
+        if len_ < 0:
+            raise ValueError(f'Bits length cannot be negative: {len_}')
         if val >= 2 ** len_:
             raise ValueError(f'value {val} cannot be represented with {len_} bits')
         self.val = val  # data is stored internally as integer
@@ -199,7 +201,7 @@
         return Bits(self.val << other, self.len + other)
 
     def __rshift__(self, other):
-        return Bits(self.val >> other, self.len - other)
+        return Bits(self.val >> other, max(self.len - other, 0))
 
     def __hash__(self):
         return hash(self.val)
```

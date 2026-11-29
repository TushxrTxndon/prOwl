# Needs a human: CI fails on main at b282c69 ('Raise the bulk discount to 15%') because the tests still encode the old 10% bulk discount. The code matches the commit's stated intent, so this is not a code bug. Tests must be updated by a human; I am not permitted to edit tests.

- **low** `shop/pricing.py:2`: BULK_DISCOUNT = 0.15 matches commit b282c69's intent. line_total(1000,10)=8500 and line_total(1000,12)=10200 are correct at 15% off.
- **medium** `tests/test_pricing.py:12`: Asserts line_total(1000, 10) == 9000 and the comment says '10% off'. Both are stale after the change to 15%. Expected value should likely be 8500, if 15% is the intended product decision.
- **medium** `tests/test_pricing.py:16`: Asserts line_total(1000, 12) == 10800, which is the 10% value. At 15% the value should likely be 10200.
- **low** `tests/test_pricing.py:1`: Reproduced locally with run_tests: 2 failed, 5 passed. The failure is deterministic (it also failed on the CI re-run), so it is not flaky or infrastructure. Next step: a human should confirm 15% is intended and update the two test expectations and the comment, or revert b282c69 if 10% was correct.

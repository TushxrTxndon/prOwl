"""Found by the real-bugs benchmark: a correct fix was blocked as "removing tests" because pytest reports each
failing subtest as an extra failed test. The count must be the same before and after a fix, and a real removal
of tests must still be caught."""
from prowl.tools import tests_ran as count_tests

BROKEN = """SUBFAILED(rolled=False) tests/test_ioutils.py::TestSpooledStringIO::test_readline_zero_length
SUBFAILED(rolled=True) tests/test_ioutils.py::TestSpooledStringIO::test_readline_zero_length
2 failed, 621 passed, 20 subtests passed in 2.63s"""
FIXED = "621 passed, 22 subtests passed in 2.54s"


def test_failing_subtests_are_not_counted_as_extra_tests():
    assert count_tests(BROKEN) == count_tests(FIXED) == 621


def test_removing_a_test_is_still_caught():
    assert count_tests("620 passed, 22 subtests passed in 2.5s") < count_tests(BROKEN)


def test_plain_failures_still_count():
    assert count_tests("FAILED tests/test_x.py::test_a\n1 failed, 8 passed in 0.1s") == 9

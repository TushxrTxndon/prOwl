# Removing the non-positive guard in decrement() lets release() inflate reservations

**Verdict: Request changes**

**Summary:** This PR removes the `ordered <= 0` check from `stock.decrement` (stock.py:3) and adds `release()` (stock.py:7-9), which calls `decrement` without validating its input.

**Impact**
- `checkout.submit_order` is not affected. It rejects `ordered <= 0` before calling `decrement` (checkout.py:5-6).
- `release()` has no such check:
  - `release(5, -3)` returns 8. A negative release increases the reservation.
  - `release(5, 0)` succeeds silently.
  - This contradicts its own docstring ("Release a positive count").
- `decrement` now contradicts its docstring ("Deduct a positive order without allowing negative inventory"). A negative `ordered` adds stock. Any future direct caller of `decrement` loses the protection.

**Evidence**
- who_uses(decrement) finds two callers: checkout.py:L7 and stock.py:L9.
- compare_tests: 2 tests pass on both the PR head and the merge base, with no new failures.
- No test covers `release()` or non-positive quantities, so this regression is invisible to the suite.

**Coverage:** I reviewed the single changed file (stock.py) completely. There are no repository guidelines at the merge base.

**Next steps**
1. Restore the guard in `decrement`.
2. Add tests for `release()` with zero and negative counts.

No cosmetic fixups were needed.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (2 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `stock.py:3`: Dropping `ordered <= 0` lets `decrement` accept zero and negative quantities. A negative quantity returns `available - ordered > available`, which adds inventory. This contradicts the docstring on line 2. `submit_order` keeps its own guard, but the new `release()` and any future direct caller do not. Restore the check.

Source line

```text
    if ordered > available:
```


```suggestion
    if ordered > available or ordered <= 0:
```

- **medium** `stock.py:9`: `release()` forwards `units_released` unvalidated. With the guard removed, `release(5, -3)` returns 8, which grows the reservation, and `release(5, 0)` is a silent no-op. Its docstring promises a positive count. There are no tests for `release()`; please add cases for 0 and negative values.

Source line

```text
    return decrement(units_reserved, units_released)
```


_Posted by prOwl, an AI agent._

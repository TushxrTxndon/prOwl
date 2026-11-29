# Review: Update shop workflow — checkout no longer prevents overselling

**Verdict: Request changes**

What changed: checkout.py stops importing stock.decrement and computes `available - ordered` inline (new checkout.py:4). This was the only changed file.

Regression: stock.decrement (stock.py:3) raises ValueError when `ordered > available`. The inline replacement keeps only the `ordered <= 0` check (checkout.py:2). So submit_order now accepts orders larger than the stock on hand and returns a negative count. For example, submit_order(available=2, ordered=5) used to raise ValueError and now returns -3. That is overselling into negative inventory.

Evidence:
- read_diff checkout.py, hunk @@ -1,7 +1,4 @@: `-    return decrement(available, ordered)` was replaced by `+    return available - ordered`.
- stock.py:2-4 documents and enforces "without allowing negative inventory".
- who_uses submit_order: the only caller is tests/test_shop.py:L10 (test_checkout_with_stock).
- compare_tests: PR head passed (2 tests) and merge base passed (2 tests), with no new failure IDs. The suite has no test for an order larger than stock, which is why this regression is not caught.

Coverage: I read the single changed file in full (read_diff checkout.py). There are no repository guidelines at the merge base. No other paths changed.

Next steps: restore the call to stock.decrement, or re-add the `ordered > available` guard. Also add a test asserting that submit_order(2, 5) raises ValueError.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (2 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `checkout.py:4`: Removing stock.decrement drops the `ordered > available` guard (stock.py:3). Orders larger than the available stock are now accepted and return negative inventory: submit_order(2, 5) returns -3 instead of raising ValueError. No existing test covers this case.

Source line

```text
    return available - ordered
```


```suggestion
    return decrement(available, ordered)
```


_Posted by prOwl, an AI agent._

# checkout.submit_order no longer prevents negative inventory

**Verdict: Request changes**

What changed: checkout.py stops calling stock.decrement(available, ordered) and computes available - ordered inline (new line 4), removing the import.

Impact: stock.decrement (stock.py:3) rejects ordered > available. The inline subtraction only keeps the ordered <= 0 check, so submit_order(available=2, ordered=5) now returns -3 instead of raising ValueError. Orders that exceed stock are accepted and inventory goes negative (oversell).

Evidence: read_diff checkout.py (whole patch reviewed, 1 of 1 files); stock.py:1-5; who_uses submit_order shows callers only in tests/test_shop.py (L1 import, L10 test_checkout_with_stock).

Tests: compare_tests shows PR head and merge base both pass (2 tests each), with no new failures. No test covers ordered > available, so the regression is not caught.

No repository guidelines matched. No cosmetic issues needing a fixup.

Next: keep using stock.decrement (or restore the ordered > available check), and add a test asserting that an order larger than available stock raises ValueError.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (2 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `checkout.py:4`: Replacing decrement() with plain subtraction drops the ordered > available guard from stock.py:3. Any order larger than available stock now succeeds and returns negative inventory instead of raising ValueError.

Source line

```text
    return available - ordered
```


```suggestion
    return decrement(available, ordered)
```


_Posted by prOwl, an AI agent._

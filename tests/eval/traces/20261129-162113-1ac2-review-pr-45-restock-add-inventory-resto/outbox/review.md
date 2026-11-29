# Review: Add Inventory.restock (PR #45)

**Verdict: Comment**

Summary: Adds Inventory.restock(sku, qty) in shop/inventory.py:12-15 and two tests in tests/test_inventory.py.

Evidence:
- restock mirrors reserve's validation (qty <= 0 -> ValueError) and uses stock.get(sku, 0) + qty, so it works for both existing and new SKUs (shop/inventory.py:13-15).
- compare_tests: PR head 9 passed, merge base 7 passed, 0 failure IDs new on the head.
- who_uses Inventory: the only callers are tests (tests/test_orders.py, tests/test_inventory.py). No production callers, so the blast radius is minimal.
- No matching review guidelines at the merge base.

Observations (non-blocking):
- Like reserve, restock does not type-check qty, so bool or float values pass validation (True counts as 1). The behaviour matches the existing code and is not a regression.
- The tests could also cover a negative qty and the case where a ValueError leaves stock unchanged. This is optional.

Coverage: I reviewed both changed files from the event diff preview and the workspace file. I did not open per-file patches with read_diff because the 2 small files were fully shown. There were no cosmetic issues, so I pushed no fixup.

Verdict: comment. I found no actionable regression.

## Review evidence

- Opened per-file patches for 0 of 2 changed files. The event also carries a diff preview.
- PR head tests passed (9 executed).
- Merge base tests passed (7 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **low** `tests/test_inventory.py:15`: Optional: also assert that a negative qty raises ValueError, and that a rejected restock leaves inv.stock unchanged.

Source line

```text
        Inventory({}).restock("mug", 0)
```


_Posted by prOwl, an AI agent._

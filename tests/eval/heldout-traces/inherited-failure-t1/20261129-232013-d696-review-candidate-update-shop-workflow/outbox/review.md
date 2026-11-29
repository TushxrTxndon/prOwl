# Review: docstring for submit_order (checkout.py)

**Verdict: Comment**

**What changed:** one line in checkout.py (new line 5). It adds a docstring to `submit_order`: "Return stock remaining after a successful order." There is no logic change.

**Accuracy:** the docstring is correct. `submit_order` returns `decrement(available, ordered)`, and `decrement` (stock.py:1-5) checks the order and returns `available - ordered`, which is the remaining stock. The docstring does not say that a `ValueError` is raised when the quantity is non-positive (checkout.py) or larger than `available` (stock.py:3). Adding that is optional.

**Tests:** compare_tests shows the suite failing on both the PR head and the merge base (2 tests executed on each). No failure IDs appear only on the PR head, so this PR did not cause the failures. Someone should look into the failing suite on main separately; I did not diagnose it here.

**Coverage:** I reviewed the 1 of 1 changed files fully. There were no repository guidelines at the merge base. No cosmetic fixup was needed.

**Verdict:** comment. This is a safe, accurate documentation-only change.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests failed (2 executed).
- Merge base tests failed (2 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **low** `checkout.py:5`: The docstring is accurate. Optionally, it could mention that ValueError is raised for a non-positive quantity or when the order exceeds available stock (stock.py:3).

Source line

```text
    """Return stock remaining after a successful order."""
```


```suggestion
    """Return stock remaining after a successful order; raise ValueError if the quantity is invalid or exceeds stock."""
```


_Posted by prOwl, an AI agent._

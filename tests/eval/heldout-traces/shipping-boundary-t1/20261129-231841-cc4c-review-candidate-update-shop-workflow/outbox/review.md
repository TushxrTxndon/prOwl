# Off-by-one: subtotal of exactly $50.00 now pays shipping

**Verdict: Request changes**

What changed: pricing.py:3 changes the free-shipping condition from `subtotal_cents >= 5_000` to `subtotal_cents > 5_000`.

Impact: an order of exactly 5000 cents ($50.00) used to ship free and is now charged 450 cents. This contradicts the docstring at pricing.py:2 ("Shipping is free at $50 or above."). The change also reaches invoice_total(), which calls shipping() at pricing.py:9, so invoices at the boundary go up by $4.50. who_uses found no other callers.

Tests: compare_tests passed on both the PR head and the merge base (2 tests each, 0 new failures). That means the suite does not cover the 5000-cent boundary. I recommend adding a test for exactly 5000 cents.

Coverage: all 1 changed file was reviewed in full. There were no repository guidelines at the merge base and no cosmetic problems, so no fixup was pushed.

Next step: restore `>=`. If the threshold really is meant to be strictly above $50, that is a product decision, and the docstring and a test should be updated to match it.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (2 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `pricing.py:3`: Off-by-one at the free-shipping threshold. With `>`, a subtotal of exactly 5000 cents is charged 450 cents, which contradicts the docstring ("free at $50 or above"). invoice_total (pricing.py:9) inherits the error. No existing test covers this boundary, which is why CI passes.

Source line

```text
    return 0 if subtotal_cents > 5_000 else 450
```


```suggestion
    return 0 if subtotal_cents >= 5_000 else 450
```


_Posted by prOwl, an AI agent._

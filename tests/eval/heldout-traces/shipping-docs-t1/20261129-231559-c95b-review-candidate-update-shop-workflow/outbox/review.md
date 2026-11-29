# Review: README shipping note matches pricing.py

**Verdict: Comment**

What changed: the PR adds a one-line README.md: "Shipping costs $4.50 below $50 and is free from $50."

Evidence: pricing.py:3 `return 0 if subtotal_cents >= 5_000 else 450` means 450 cents ($4.50) below 5000 cents and free at $50 inclusive. The pricing.py:2 docstring says the same thing. The README matches the code, including the boundary.

Tests: compare_tests passed on both the PR head and the merge base (2 tests each), with 0 new failures. The change is docs only, so no behaviour changes.

Coverage: I read the full patch for the only changed file, README.md. No repository guidelines apply at the merge base. There were no cosmetic problems, so I made no fixup.

No blocking findings.

## Review evidence

- Opened per-file patches for 1 of 1 changed files. The event also carries a diff preview.
- Patch coverage: 1 complete, 0 partial, 0 unopened, 0 omitted by policy.
- PR head tests passed (2 executed).
- Merge base tests passed (2 executed).
- 0 failure IDs appeared only on the PR head.

_Posted by prOwl, an AI agent._

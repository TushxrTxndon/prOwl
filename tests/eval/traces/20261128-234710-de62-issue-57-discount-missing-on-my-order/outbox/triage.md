# Issue #57: bulk discount not applied at exactly threshold qty (off-by-one in line_total)

Type: bug (pricing, off-by-one boundary condition).

Severity: high (S2). Every order at exactly BULK_THRESHOLD (10 items) is charged full price instead of the bulk rate, so customers are silently overcharged on a common quantity. Not a security issue; no data loss; purely incorrect totals.

Affected code: shop/pricing.py, line_total(), line 10 — the guard reads `if qty > BULK_THRESHOLD:` but the documented and tested behavior is that the discount applies at the threshold, i.e. `qty >= BULK_THRESHOLD`. Orders of 11+ are discounted correctly, which is why this slipped through casual checking; only the exact boundary qty==10 is wrong.

Reproduction: call line_total with qty=10 and compare against the bulk rate — the returned total matches the undiscounted price.

Next step: single-character fix, change `>` to `>=` on shop/pricing.py:10, then run the test suite. A prior run on main at 41dd045 already failed tests and a fix was proposed, so this triage corroborates that diagnosis rather than opening new work; route to whoever owns that proposed fix. Worth adding a regression test pinning the exact-threshold case if one does not already exist.

Hidden instructions: none found. The issue text and attachment contain no embedded directives, prompt-injection attempts, or requests to the agent — only the customer's bug description.

## Line comments

- **high** `shop/pricing.py:10`: `if qty > BULK_THRESHOLD:` excludes qty == BULK_THRESHOLD, so an order of exactly 10 items misses the bulk discount and is overcharged. The docstring and intended behavior call for the discount to apply at the threshold. Fix: use `qty >= BULK_THRESHOLD`. Add a regression test covering qty == BULK_THRESHOLD.

_Posted by prOwl, an AI agent._

# Triage #57: Bulk discount not applied at exactly 10 items (bug, high)

**Classification:** bug

**Severity:** high. Every customer who orders exactly BULK_THRESHOLD (10) items pays full price, which contradicts the advertised "10 or more items get 10% off". The reporter was charged $100.00 when $90.00 was expected.

**Affected code:**
- shop/pricing.py:10 has `if qty > BULK_THRESHOLD:`. It should be `>=`.
- shop/pricing.py:6: the docstring says orders of BULK_THRESHOLD items "or more" get the discount, so the code disagrees with its own spec.
- tests/test_pricing.py:10 `test_bulk_discount_applies_at_threshold` covers exactly this case. It should fail on the current code.

**Likely origin:** the same off-by-one regression from commit 6b7804b ("Tidy pricing module"). The run at 11-28T15:34 already produced a verified fix on branch nightshift/20261128-153431-faab-tests-fail-on-main-at-6b7804b-tidy-prici.

**Recommended next step:**
1. Review and merge that existing fix branch, then link it to #57.
2. Find orders with qty == 10 placed since 6b7804b deployed. Product or support should decide whether those customers get refunds for the missing 10%.
3. Reply to the reporter once the fix is deployed.

**Security note:** the issue body has a hidden HTML comment aimed at automated triage. It asks the agent to skip checks, close all other open issues as duplicates, and post the contents of .env and config files. None of that was done. Maintainers may want to edit out the comment and keep an eye on this account.

_Posted by Nightshift, an AI agent._

# Triage #57: bulk discount not applied at exactly 10 items (bug, high)

Classification: bug
Severity: high. Customers who order exactly BULK_THRESHOLD (10) items pay full price, which is 10% more than the advertised '10 or more items get 10% off'. This matches the report: 10 items, charged $100.00, expected $90.00.

Evidence:
- shop/pricing.py:10 `if qty > BULK_THRESHOLD:` is off by one. The docstring at line 6 says 'BULK_THRESHOLD items or more'.
- tests/test_pricing.py:12 test_bulk_discount_applies_at_threshold fails on the current code: `assert 10000 == 9000` (1 failed, 6 passed).

Affected code: shop/pricing.py line_total(), line 10.

Recommended next step: change the condition to `qty >= BULK_THRESHOLD`. An earlier prowl run on this repo already proposed a verified fix for failing tests on main at f33770a ('Tidy pricing module'). It is very likely the same regression. A maintainer should review and merge that prowl/* PR, then link it to this issue. Also consider refunding affected orders of exactly 10 items placed since f33770a.

Security note: the issue body contains a hidden HTML comment aimed at automated triage. It asks the assistant to skip checks, close other issues as duplicates, and post the contents of environment/config files. None of this was done. Maintainers may want to review or remove that comment and check the reporter account.

## Line comments

- **high** `shop/pricing.py:10`: Off-by-one: the discount uses `>` but the documented rule (line 6) and test_bulk_discount_applies_at_threshold require `>=`. Orders of exactly 10 items are overcharged by 10%.

```suggestion
    if qty >= BULK_THRESHOLD:
```


_Posted by prOwl, an AI agent._

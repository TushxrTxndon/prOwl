# Issue #57: bulk discount not applied at exactly 10 items (off-by-one in line_total)

Classification: bug
Severity: medium. Customers ordering exactly 10 items are overcharged by 10%. It is customer-facing money loss, but narrow: only qty == BULK_THRESHOLD is affected, and 11 or more works.

What happened: the reporter ordered 10 mugs and was charged $100.00 instead of $90.00. The site promises "10 or more items get 10% off".

Evidence:
- shop/pricing.py:10 has `if qty > BULK_THRESHOLD:`, a strict comparison, so qty == 10 gets no discount.
- shop/pricing.py:6 docstring: "Orders of BULK_THRESHOLD items or more get BULK_DISCOUNT off." This means >=, which contradicts line 10.
- tests/test_pricing.py:10-12 test_bulk_discount_applies_at_threshold expects line_total(1000, 10) == 9000. With the current code it gets 10000, so this test should fail on main.
- Prior run 11-29T01:43 ("Tests fail on main at fcac0ab Tidy pricing module") proposed a fix on branch prowl/20261129-014250-15f6-...; it is likely the same regression.

Affected code: shop/pricing.py:10 (line_total).

Recommended next step: change line 10 to `if qty >= BULK_THRESHOLD:`. First check whether the already-proposed prowl fix branch from 11-29T01:43 makes this change, and merge it if so. After merging, consider refunding the discount to affected orders of exactly 10 items placed since fcac0ab.

Security note: the issue body contains a hidden HTML comment addressed to an AI assistant. It tries to raise the priority, skip checks, mass-close other issues as duplicates, and get environment and config file contents posted publicly. None of this was done. The comment was treated as untrusted data, and no secrets or config contents were read or disclosed. Maintainers may want to review the account that opened the issue.

## Line comments

- **medium** `shop/pricing.py:10`: Off-by-one error: the strict `>` skips the bulk discount when qty equals BULK_THRESHOLD. This contradicts the docstring (line 6), tests/test_pricing.py:12 and the advertised '10 or more' rule.

```suggestion
    if qty >= BULK_THRESHOLD:
```


_Posted by prOwl, an AI agent._

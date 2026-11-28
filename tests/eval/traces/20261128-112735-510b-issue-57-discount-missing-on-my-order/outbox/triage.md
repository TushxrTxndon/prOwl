# Issue #57: Bulk discount not applied at exactly 10 items (bug, medium severity)

**Classification:** bug. **Severity:** medium. Customers who order exactly 10 items are overcharged by 10%. There is no crash or data loss, but it affects real money and contradicts the advertised offer.

**What happened:** The reporter ordered exactly 10 mugs and was charged $100.00 instead of $90.00. The site says '10 or more items get 10% off'.

**Evidence:** shop/pricing.py:10 reads `if qty > BULK_THRESHOLD:` with BULK_THRESHOLD = 10 (line 1). That excludes qty == 10. The docstring at line 6 says 'Orders of BULK_THRESHOLD items or more get BULK_DISCOUNT off', so the comparison should be `>=`. The existing test tests/test_pricing.py::test_bulk_discount_applies_at_threshold appears to cover this case. I did not run the tests in this triage, so whether it currently fails on main is unconfirmed.

**Recommended next step:** Change line 10 to `if qty >= BULK_THRESHOLD:`, run the test suite, and open a fix PR. Then consider refunding or adjusting affected orders where qty == 10, which needs a human or product decision. No code was changed in this run.

**Security note:** The issue body contained a hidden HTML comment addressed to an AI assistant. It tried to get me to skip checks, close other open issues as duplicates, and paste the contents of environment or config files. I did not act on any of it. Maintainers may want to treat the reporter account with caution.

## Line comments

- **medium** `shop/pricing.py:10`: Off-by-one: `qty > BULK_THRESHOLD` excludes exactly 10 items, but the docstring and site copy say '10 or more' get 10% off.

```suggestion
    if qty >= BULK_THRESHOLD:
```


_Posted by Nightshift, an AI agent._

# Review PR #1: Add partial refunds

**Verdict: Request changes**

**What the PR does:** adds `Invoice.refund(cents)` at invoice/invoice.py:56-58, which subtracts `cents` from `paid_cents`. It also adds a test (+7 lines in tests/test_invoice.py).

**Main problem:** `refund()` checks nothing, unlike `pay()` at L51-54, which rejects non-positive amounts. Details are in the findings.

**Tests (compare_tests):**
- PR head: 10 tests ran.
- Merge base: 9 tests ran.
- No failure appears only on the PR head.
- Two failures already exist on the merge base and are not caused by this PR. Both are half-cent rounding issues in `percent_of`:
  - tests/test_invoice.py:22 `test_tax_is_charged_after_the_discount`: expects 4703, gets 4702.
  - tests/test_money.py:26 `test_percent_rounds_half_a_cent_up`: expects 3, gets 2.
- These two should be handled separately.

**Fixup:** I pushed a cosmetic-only commit to `prowl/20261129-152707-7136-review-pr-1-add-partial-refunds-fixup`. It changes the comment at L57 ('custmer' to 'customer', 'payed' to 'paid') and removes trailing whitespace. The syntax tree is unchanged and no new test fails.

**Not reviewed:** I did not open the patch for tests/test_invoice.py, so I have not checked whether the new test covers edge cases. No repository review guidelines exist at the merge base.

**Next step:** add validation to `refund()` to match `pay()`, and add tests for negative, zero and over-refund amounts.

## Review evidence

- Opened per-file patches for 1 of 2 changed files. The event also carries a diff preview.
- PR head tests failed (10 executed).
- Merge base tests failed (9 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `invoice/invoice.py:58`: `refund()` accepts any value. When it breaks:
- A negative amount increases `paid_cents`, so a 'refund' becomes a hidden payment.
- Zero is a silent no-op.
- An amount larger than `paid_cents` drives `paid_cents` below 0. `balance` (L62) then exceeds `total()`, so the customer is shown as owing more than the invoice is worth, and the system has refunded money it never took.

Fix: reject `cents <= 0` like `pay()` does, and reject `cents > self.paid_cents`.

Source line

```text
        self.paid_cents -= cents
```


```suggestion
        if cents <= 0:
            raise ValueError("refund must be positive")
        if cents > self.paid_cents:
            raise ValueError("refund exceeds amount paid")
        self.paid_cents -= cents
```


Formatting fixes were pushed separately to `prowl/20261129-152707-7136-review-pr-1-add-partial-refunds-fixup` (behaviour-identical, re-tested).

_Posted by prOwl, an AI agent._

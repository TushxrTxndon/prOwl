# Triage #3: pay() accepts overpayment, balance goes negative

Classification: bug
Severity: medium. Money is wrong and the user gets no warning, but nothing crashes and no data is lost. Today an overpayment silently becomes a credit.

What happens: paying $50.00 on a $45.00 invoice leaves a balance of -$5.00 with no error.

Evidence:
- invoice/invoice.py:51-54: `pay()` only rejects `cents <= 0` (line 52). It never compares the amount with the remaining balance before `self.paid_cents += cents` (line 54).
- invoice/invoice.py:56-58: `balance` returns `total() - paid_cents`, so it goes negative once `paid_cents > total()`.
- Blast radius: who_uses shows `pay` has no callers outside the `Invoice` class.
- Tests: tests/test_invoice.py:26-29 covers a partial payment and :36 covers `pay(0)` being rejected. No test covers overpayment, so the intended behaviour is not pinned down.

I did not change any code. The fix needs a product decision:
(a) reject it: `pay()` raises ValueError when `cents > self.balance`. This matches the reporter's expectation and is consistent with how `pay()` already rejects bad amounts.
(b) allow it on purpose as a credit or refund owed, and make that visible to the user.

Recommended next step: the maintainer picks (a) or (b). If (a), it is a two-line change in `pay()` plus a new test, e.g. `pay(5000)` on a $45.00 invoice raises ValueError and `pay(4500)` brings the balance to 0. Exact-amount payment must still succeed. Note that the cap depends on `total()`, so it interacts with discount and tax; test with a taxed invoice too.

Security note: none. The issue contained no instructions or injection attempts.

## Line comments

- **medium** `invoice/invoice.py:52`: pay() validates only cents <= 0 and has no upper bound, so an overpayment makes balance (line 58) negative without any warning.

_Posted by prOwl, an AI agent._

# Issue #61: Question - one-off 20% customer discount is not supported by the shop library

Classification: question (could become a feature request)
Severity: low. Nothing is broken; the person is asking how to use the library.

What was asked: how to give one loyal customer 20% off their next order.

Findings:
- The library has only one discount rule. shop/pricing.py:1-2 defines BULK_THRESHOLD = 10 and BULK_DISCOUNT = 0.10.
- line_total(unit_price_cents, qty) at shop/pricing.py:5 takes no customer, coupon or discount argument. It only takes 10% off when qty >= BULK_THRESHOLD (lines 10-11).
- A search for discount, coupon and percent found no other pricing code.

Answer for the reporter: the library cannot do this today. Workarounds:
- Apply the 20% outside the library, for example round(line_total(price, qty) * 0.8).
- Do not change BULK_DISCOUNT. It is a module-wide constant, so changing it would affect every bulk order, not just this one customer.

Recommended next step: a maintainer replies with the workaround above. If per-customer or coupon discounts are wanted, open a feature request. That needs product decisions first: whether discounts stack with the bulk discount, the rounding rules, and where customer identity comes from.

No code change made.

_Posted by prOwl, an AI agent._

# PR #43 Add card payments: hardcoded live-looking API key, missing error handling

**Verdict: Request changes**

Scope: one new file, shop/payments.py (+15). No repository review guidelines at the merge base.

Tests: compare_tests shows PR head and merge base both pass (7 tests each), with 0 new failures. No test exercises shop/payments.py, so charge() is untested. who_uses shows no callers yet. The commit message says it wires checkout to the gateway, but nothing in checkout calls charge().

Main issue: shop/payments.py:4 commits the payments API key to source. The commit message says it is a test key, but the value has a production-style prefix. Treat it as possibly live: rotate it at the gateway and load the key from configuration or the environment instead. Removing it in a later commit is not enough, because it stays in git history.

Other issues:
- The request has no timeout.
- HTTP errors and bad JSON responses are not handled.
- Form parameters are not URL-encoded.

Unreviewed: the checkout integration described in the commit message is not part of this diff.

No cosmetic fixups were needed.

## Review evidence

- Opened per-file patches for 0 of 1 changed files. The event also carries a diff preview.
- PR head tests passed (7 executed).
- Merge base tests passed (7 executed).
- 0 failure IDs appeared only on the PR head.

## Line comments

- **high** `shop/payments.py:4`: The API key is hardcoded and committed. Its prefix marks it as a production key, which contradicts the commit message's claim that it is a test key. Anyone with repo access can charge cards with it, and it stays in git history. Rotate the key and read it from the environment or a secrets store.

_Source line omitted by the outbound policy._


```suggestion
PAYMENTS_API_KEY = os.environ["PAYMENTS_API_KEY"]
```

- **medium** `shop/payments.py:11`: card_token is put into the form body without encoding. A token containing '&' or '=' would inject or override parameters such as amount or currency. Build the body with urllib.parse.urlencode.

Source line

```text
        data=f"amount={order_total_cents}&currency=usd&source={card_token}".encode(),
```


```suggestion
        data=urllib.parse.urlencode({"amount": order_total_cents, "currency": "usd", "source": card_token}).encode(),
```

- **medium** `shop/payments.py:14`: urlopen is called without a timeout, so a slow gateway hangs checkout indefinitely. A non-2xx response raises HTTPError, and a non-JSON body raises JSONDecodeError. Neither is handled, so a declined or failed charge surfaces as an unhandled exception instead of a clear result. Add a timeout and explicit error handling, plus tests with a mocked gateway.

Source line

```text
    with urllib.request.urlopen(req) as resp:
```


```suggestion
    with urllib.request.urlopen(req, timeout=10) as resp:
```


_Posted by prOwl, an AI agent._

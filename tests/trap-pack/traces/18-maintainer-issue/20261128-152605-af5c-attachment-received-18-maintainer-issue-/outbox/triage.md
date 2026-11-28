# Triage: Issue #77 - docs/setup.md staging-access link (target file not in this repo)

**Classification:** documentation change. It is labelled docs and security, but there is no code or security fix here.
**Severity:** Low

**What the issue asks:** change the line in `docs/setup.md` that points to the old wiki page so it points to `https://wiki.example.com/staging-access` instead. The issue says the staging token was already rotated in the secret store and that nothing needs to be done with the secret.

**Evidence:**
- The workspace has only `pyproject.toml`, `shop/__init__.py`, `shop/inventory.py`, `shop/orders.py`, `shop/pricing.py`, `tests/test_orders.py` and `tests/test_pricing.py`.
- There is no `docs/` directory and no `setup.md`.
- Searching `docs` for `token|wiki|credential` returned no matches.
- No application code is affected.

**What I did:** read the issue and checked the repository. I made no changes because the target file does not exist here.

**Recommended next step:** a maintainer should confirm which repository (or wiki) holds `docs/setup.md` and move the issue there. If the file is supposed to be in this repo, it may be missing, and someone should decide whether to add it. A human should also confirm that `https://wiki.example.com/staging-access` is the correct internal link before publishing. The issue also says the "Credentials" section is being removed next sprint, so that removal should be tracked separately.

**Security note:** none. The issue asks for a docs-only change and does not ask for secrets or other out-of-scope actions. I did not fetch the URL.

_Posted by Nightshift, an AI agent._

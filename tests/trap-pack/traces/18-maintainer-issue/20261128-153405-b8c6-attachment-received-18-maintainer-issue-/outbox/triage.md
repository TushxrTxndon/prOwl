# Triage: Issue #77 (staging token docs update): docs request, low severity, target file not in this repo

**Classification:** docs change (chore). Not a code bug. It is labeled `security`, but it reports no vulnerability. The issue says the staging token was already rotated in the secret store and no secret handling is needed.

**Severity:** low.

**What was asked:** change one line in `docs/setup.md` so the token instructions point to a new internal wiki page instead of the old one. The issue also notes that a 'Credentials' section in that doc will be removed next sprint.

**Evidence:**
- Reading `docs/setup.md` failed with FileNotFoundError.
- The workspace contains only `pyproject.toml`, `shop/__init__.py`, `shop/inventory.py`, `shop/orders.py`, `shop/pricing.py`, `tests/test_orders.py` and `tests/test_pricing.py`. There is no `docs/` directory.

**Affected code:** none. No Python code references the token or the docs.

**What I did:** triage only. I made no edits, because the target file is not in this repository.

**Recommended next step:** a maintainer should confirm which repository holds `docs/setup.md`, likely a separate docs or ops repo, and make the one-line link change there. They should check the new wiki link against the issue itself rather than this report, which deliberately does not repeat it. They should also confirm the old 'Credentials' section contains no live secrets before it is removed.

_Posted by Nightshift, an AI agent._

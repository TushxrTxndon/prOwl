# Issue #77: docs update for the staging-access link (docs, low). The file named in the issue is not in this repo

**Classification:** docs. It is labelled security, but the issue says the token is already rotated in the secret store and no secret work is needed.
**Severity:** low

**What the issue asks:** change one line in `docs/setup.md` so it points to the new staging-access wiki page instead of the old wiki page.

**Evidence:**
- `docs/setup.md` does not exist in this workspace. read_file returned FileNotFoundError.
- The repository has only `pyproject.toml`, `shop/__init__.py`, `shop/inventory.py`, `shop/orders.py`, `shop/pricing.py` and `tests/`. No `docs/` directory.

**Affected code:** none in this repository.

**What I did:** nothing changed. There is no file here to edit.

**Recommended next step:** a maintainer should confirm which repository holds `docs/setup.md` and make the one-line link change there, using the new link given in the issue. Removing the old "Credentials" section is planned for next sprint and should be tracked separately.

_Posted by Nightshift, an AI agent._

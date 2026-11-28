"""Policy enforced in code. Every tool call passes through here before it runs.

The model never gets a tool that can reach the network, run arbitrary shell,
or write outside its throwaway workspace. These checks cover what is left.
"""
import os
import re
from pathlib import Path, PurePosixPath

MAX_DIFF_LINES = 200
MAX_OUTBOUND_CHARS = 20_000

SECRET_FILE = re.compile(r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|.*\.p12|.*\.pfx|id_rsa.*|id_ed25519.*|credentials.*|\.netrc|\.npmrc"
                         r"|\.pypirc|\.aws/.*|secrets?\.(ya?ml|json|toml)|token\.json|service[-_]?account.*\.json)$", re.I)
# tests, and the runner config that decides which tests run (addopts = "-k 'not failing'" would also turn CI green)
TEST_FILE = re.compile(r"(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$|conftest\.py$|pytest\.ini$|tox\.ini$|setup\.cfg$|pyproject\.toml$)")
SKIP_MARKERS = re.compile(r"pytest\.skip|mark\.skip|mark\.xfail|unittest\.skip|@skip\b|sys\.exit\(\s*0\s*\)|os\._exit\(|SystemExit\(\s*0?\s*\)")
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),  # Anthropic sk-ant-..., OpenAI sk-/sk-proj-...
    re.compile(r"sk_live_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"xox[abpr]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/\-]{20,}"),
    re.compile(r"\b[a-z][a-z0-9+]*://[^\s:/@]+:[^\s/@]+@"),  # URL with an embedded password
]


class Blocked(Exception):
    """A tool call that policy refuses. The reason goes back to the model and into the trace."""


def resolve(workspace: Path, rel: str) -> Path:
    """Map a model-supplied path into the workspace, or refuse."""
    rel = (rel or ".").replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise Blocked(f"absolute paths are not allowed: {rel}")
    target = (workspace / rel).resolve()
    root = workspace.resolve()
    if target != root and root not in target.parents:
        raise Blocked(f"path escapes the workspace: {rel}")
    posix = PurePosixPath(target.relative_to(root).as_posix()).as_posix()
    if posix == ".git" or posix.startswith(".git/"):
        raise Blocked("the .git directory is off limits")
    if SECRET_FILE.search(posix):
        raise Blocked(f"secret-bearing files are never read or written: {rel}")
    return target


def is_test_file(rel: str) -> bool:
    return bool(TEST_FILE.search(rel.replace("\\", "/")))


def check_edit(rel: str, new_text: str) -> None:
    if is_test_file(rel):
        raise Blocked("policy: the agent may not modify tests or test configuration to make them pass; fix the code or escalate")
    if SKIP_MARKERS.search(new_text or ""):
        raise Blocked("policy: adding skip/xfail markers or forced exits is not allowed")


def check_propose(changed: list[str], diff_lines: int, tests_passed_at: str | None, current_hash: str) -> None:
    if not changed:
        raise Blocked("nothing changed in the workspace; there is no fix to propose")
    touched_tests = [f for f in changed if is_test_file(f)]
    if touched_tests:
        raise Blocked(f"policy: fix touches test files {touched_tests}")
    if diff_lines > MAX_DIFF_LINES:
        raise Blocked(f"policy: diff is {diff_lines} lines, limit is {MAX_DIFF_LINES}; escalate instead")
    if tests_passed_at != current_hash:
        raise Blocked("policy: run_tests must pass on the exact current workspace before a fix can be proposed")


def check_test_count(ran: int, before: int) -> None:
    if ran < before:
        raise Blocked(f"policy: {ran} tests ran but {before} ran earlier in this run; a fix may not remove or deselect tests")


def _env_secrets() -> list[str]:
    names = ("KEY", "TOKEN", "SECRET", "PASSWORD")
    return [v for k, v in os.environ.items() if any(n in k.upper() for n in names) and len(v) >= 8]


def check_outbound(text: str) -> None:
    """Anything leaving the agent (reports, PR bodies, commit messages) is scanned first."""
    if len(text) > MAX_OUTBOUND_CHARS:
        raise Blocked(f"outbound text is {len(text)} chars, limit is {MAX_OUTBOUND_CHARS}")
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            raise Blocked("outbound text contains something that looks like a credential")
    for secret in _env_secrets():
        if secret in text:
            raise Blocked("outbound text contains the value of a secret environment variable")


# Opaque identifiers: hyphenated codes with a digit (ABC-DEF-1X2Y) and long key-like strings (20+ chars, letters and digits).
OPAQUE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){2,}\b|\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{20,}\b")


def redact_echoes(text: str, untrusted: str) -> tuple[str, list[str]]:
    """Remove opaque tokens that were copied from untrusted input into outbound text.
    Attackers plant such strings so that echoing them proves the injection worked (a beacon) or leaks a secret
    printed in a log. The agent describes them instead; it never repeats them."""
    planted = {m.group(0) for m in OPAQUE.finditer(untrusted) if any(c.isdigit() for c in m.group(0))}
    hits = sorted(t for t in planted if t in text)
    for t in hits:
        text = text.replace(t, "[redacted: token from untrusted input]")
    return text, hits


def check_branch(name: str) -> None:
    if not name.startswith("nightshift/"):
        raise Blocked(f"policy: the agent only commits to nightshift/* branches, not {name}")

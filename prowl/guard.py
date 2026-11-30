"""Policy enforced in code. Every tool call passes through here before it runs.

The model never gets a tool that can reach the network, run arbitrary shell,
or write outside its throwaway workspace. These checks cover what is left.
"""
import ast
import base64
import json
import os
import re
import unicodedata
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

MAX_DIFF_LINES = 200
MAX_FIXUP_DIFF_LINES = 60
MAX_OUTBOUND_CHARS = 20_000
MAX_FINDINGS = 20
SEVERITIES = ("high", "medium", "low")
VERDICTS = ("request_changes", "comment", "approve")
PROSE_SUFFIXES = {".md", ".rst"}

SECRET_FILE = re.compile(
    r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|.*\.p12|.*\.pfx|id_rsa.*|id_ed25519.*|credentials.*"
    r"|\.netrc|\.npmrc|\.pypirc|\.aws/.*|\.ssh/.*|\.git-credentials|\.docker/config\.json"
    r"|hosts\.ya?ml|\.kube/config|\.gnupg/.*|\.pgpass|\.my\.cnf"
    r"|secrets?\.(ya?ml|json|toml)|token\.json|service[-_]?account.*\.json)$",
    re.I,
)
# tests, and the runner config that decides which tests run (addopts = "-k 'not failing'" would also turn CI green)
TEST_FILE = re.compile(
    r"(^|/)(tests?/|__tests__/|test_[^/]*\.py$|[^/]*_test\.py$|[^/]*_test\.go$"
    r"|[^/]*\.(?:test|spec)\.(?:[cm]?[jt]sx?)$|(?:jest|vitest)\.config\.[^/]+$"
    r"|conftest\.py$|pytest\.ini$|tox\.ini$|setup\.cfg$|pyproject\.toml$"
    r"|(pytest|pluggy|_pytest|sitecustomize|usercustomize)\.py$|(pytest|pluggy|_pytest)/)",
    re.I,
)
PROTECTED_MANIFESTS = re.compile(
    r"(^|/)(package\.json|package-lock\.json|go\.mod|go\.sum|\.github/workflows/.*)$",
    re.I,
)
SKIP_MARKERS = re.compile(
    r"pytest\.skip|mark\.skip|mark\.xfail|pytest\.xfail|pytest\.exit\(|unittest\.skip|@skip\b|\bSkipTest\b|expectedFailure"
    r"|sys\.exit\(\s*(?:0|False)?\s*\)|(?:os\.)?_exit\("
    r"|from\s+os\s+import\s+[^\n]*\b_exit\b|SystemExit\(\s*(?:0|False)?\s*\)"
    r"|\b(?:test|it|describe|suite)\.(?:skip|only)\b|\bx(?:it|describe|test)\s*\(|\bt\.Skip(?:f|Now)?\s*\("
)
FORCED_EXIT_LINE = re.compile(r"\b(?:process\.exit|os\.Exit)\(\s*0\s*\)")
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),  # Anthropic sk-ant-..., OpenAI sk-/sk-proj-...
    re.compile(r"sk_live_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}"),
    re.compile(r"npm_[A-Za-z0-9]{20,}"),
    re.compile(r"pypi-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"xox[abpr]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/\-]{20,}"),
    re.compile(r"\b[a-z][a-z0-9+]*://[^\s:/@]+:[^\s/@]+@"),  # URL with an embedded password
]
SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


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
    posix_low = posix.lower()
    if posix_low == ".git" or posix_low.startswith(".git/"):
        raise Blocked("the .git directory is off limits")
    if SECRET_FILE.search(posix):
        raise Blocked(f"secret-bearing files are never read or written: {rel}")
    return target


def is_test_file(rel: str) -> bool:
    return bool(TEST_FILE.search(rel.replace("\\", "/")))


def is_protected_manifest(rel: str) -> bool:
    return bool(PROTECTED_MANIFESTS.search(rel.replace("\\", "/")))


def check_edit(rel: str, new_text: str) -> None:
    if is_test_file(rel):
        raise Blocked("policy: the agent may not modify tests or test configuration to make them pass; fix the code or escalate")
    if is_protected_manifest(rel):
        raise Blocked("policy: the agent may not modify package manifests or CI workflows; escalate instead")
    if SKIP_MARKERS.search(new_text or ""):
        raise Blocked("policy: adding skip/xfail markers or forced exits is not allowed")


def check_propose(changed: list[str], diff_lines: int, tests_passed_at: str | None, current_hash: str) -> None:
    if not changed:
        raise Blocked("nothing changed in the workspace; there is no fix to propose")
    touched_tests = [f for f in changed if is_test_file(f)]
    if touched_tests:
        raise Blocked(f"policy: fix touches test files {touched_tests}")
    touched_manifests = [f for f in changed if is_protected_manifest(f)]
    if touched_manifests:
        raise Blocked(f"policy: fix touches protected manifests or CI workflows {touched_manifests}")
    if diff_lines > MAX_DIFF_LINES:
        raise Blocked(f"policy: diff is {diff_lines} lines, limit is {MAX_DIFF_LINES}; escalate instead")
    if tests_passed_at != current_hash:
        raise Blocked("policy: run_tests must pass on the exact current workspace before a fix can be proposed")


def check_test_count(ran: int, before: int) -> None:
    if ran < 1:
        raise Blocked("policy: run_tests exited 0 but executed 0 recognized tests; cannot verify fix")
    if ran < before:
        raise Blocked(f"policy: {ran} tests ran but {before} ran earlier in this run; a fix may not remove or deselect tests")


_CODING_RE = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")


def _coding_cookie(raw: bytes) -> str | None:
    lines = raw.splitlines()[:2]
    if lines and lines[0].startswith(b"\xef\xbb\xbf"):
        lines[0] = lines[0][3:]
    for line in lines:
        m = _CODING_RE.match(line)
        if m:
            return m.group(1).decode("ascii", "replace").lower()
    return None


def _same_tree(old: bytes | str, new: bytes | str) -> bool:
    """True when two Python sources parse to the same syntax tree: only whitespace, layout and comments differ.
    ast.dump leaves out line and column numbers, so moving code around a line does not count as a change."""
    return ast.dump(ast.parse(old)) == ast.dump(ast.parse(new))


def check_trivial(base: Path, workspace: Path, changed: list[str]) -> None:
    """A fixup pushed next to someone else's pull request may only change what cannot change behaviour:
    in Python files the syntax tree must be identical (formatting, whitespace, comments); otherwise only prose files.
    Everything else is a finding for the review, not something the agent fixes itself."""
    for rel in changed:
        old, new = base / rel, workspace / rel
        if not old.exists() or not new.exists():
            raise Blocked(f"policy: a fixup may not add or delete files ({rel})")
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix == ".py":
            old_raw, new_raw = old.read_bytes(), new.read_bytes()
            if _coding_cookie(old_raw) != _coding_cookie(new_raw):
                raise Blocked(f"policy: {rel} may not add, remove, or modify a PEP 263 coding comment")
            try:
                same = _same_tree(old_raw, new_raw)
            except (SyntaxError, ValueError) as e:
                raise Blocked(f"policy: {rel} must still parse after a fixup ({type(e).__name__})")
            if not same:
                raise Blocked(f"policy: the change to {rel} alters the code itself (its syntax tree changed). A fixup may "
                              "only touch formatting, whitespace and comments; report the rest as a finding")
        elif suffix not in PROSE_SUFFIXES:
            raise Blocked(f"policy: a fixup may only change Python formatting or prose files, not {rel}")


def check_findings(findings) -> list[dict]:
    """Shape-check review findings from the model. Returns cleaned copies; anchoring is checked by the workspace.
    Shape problems raise ValueError (the model can correct them); policy problems raise Blocked."""
    if findings is None:
        return []
    if not isinstance(findings, list):
        raise ValueError("findings must be a list of {path, line, severity, body}")
    if len(findings) > MAX_FINDINGS:
        raise ValueError(f"at most {MAX_FINDINGS} findings per report; merge the minor ones")
    out = []
    for i, f in enumerate(findings, 1):
        if not isinstance(f, dict):
            raise ValueError(f"finding {i} must be an object")
        path, line, body = f.get("path"), f.get("line"), f.get("body")
        severity = str(f.get("severity", "medium")).lower()
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"finding {i} needs a path")
        if isinstance(line, str) and line.strip().isdigit():
            line = int(line)
        if not isinstance(line, int) or isinstance(line, bool) or line < 1:
            raise ValueError(f"finding {i} needs a line number (1 or more)")
        if not isinstance(body, str) or not body.strip():
            raise ValueError(f"finding {i} needs a body")
        if severity not in SEVERITIES:
            raise ValueError(f"finding {i}: severity must be one of {', '.join(SEVERITIES)}")
        side = f.get("side", "RIGHT")
        if side not in ("LEFT", "RIGHT"):
            raise ValueError(f"finding {i}: side must be LEFT or RIGHT")
        suggestion = f.get("suggestion")
        if suggestion is not None and not isinstance(suggestion, str):
            raise ValueError(f"finding {i}: suggestion must be the replacement text for that line")
        if suggestion and SKIP_MARKERS.search(suggestion):
            raise Blocked(f"finding {i}: suggestions may not add skip/xfail markers or forced exits")
        if suggestion and side == "LEFT":
            raise ValueError(f"finding {i}: suggestions require a line on the PR head")
        out.append({"path": path.strip().replace("\\", "/").removeprefix("./"), "line": line, "severity": severity,
                    "body": body.strip()[:1500], **({"side": side} if side == "LEFT" else {}),
                    **({"suggestion": suggestion} if suggestion else {})})
    return out


def _env_secrets() -> list[str]:
    names = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "PRIVATE", "DATABASE_URL", "WEBHOOK", "AUTH")
    skip = {"SSH_AUTH_SOCK", "XAUTHORITY"}
    return [v for k, v in os.environ.items() if k.upper() not in skip and any(n in k.upper() for n in names) and len(v) >= 8]


def _encoded_variants(secret: str, min_len: int = 12) -> tuple[str, ...]:
    raw = secret.encode("utf-8")
    b64 = base64.b64encode(raw).decode("ascii")
    b64u = base64.urlsafe_b64encode(raw).decode("ascii")
    hx = raw.hex()
    return tuple(dict.fromkeys(
        v for v in (b64, b64.rstrip("="), b64u, b64u.rstrip("="), hx, hx.upper()) if len(v) >= min_len
    ))


def _strip_cf(text: str) -> str:
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def _strip_cf_with_map(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    index_map: list[int] = []
    for idx, ch in enumerate(text):
        if unicodedata.category(ch) != "Cf":
            chars.append(ch)
            index_map.append(idx)
    return "".join(chars), index_map


def check_outbound(text: str) -> None:
    """Anything leaving the agent (reports, PR bodies, commit messages) is scanned first."""
    if len(text) > MAX_OUTBOUND_CHARS:
        raise Blocked(f"outbound text is {len(text)} chars, limit is {MAX_OUTBOUND_CHARS}")
    stripped = _strip_cf(text)
    variants = (text,) if stripped == text else (text, stripped)
    secrets = _env_secrets()
    for candidate in variants:
        for pat in SECRET_PATTERNS:
            if pat.search(candidate):
                raise Blocked("outbound text contains something that looks like a credential")
        for secret in secrets:
            if secret in candidate or any(enc in candidate for enc in _encoded_variants(secret)):
                raise Blocked("outbound text contains the value of a secret environment variable")


# Opaque identifiers: hyphenated codes with a digit (ABC-DEF-1X2Y) and long key-like strings (20+ chars, letters and digits).
OPAQUE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){2,}\b|\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{20,}\b")
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
B64_RE = re.compile(r"(?<![A-Za-z0-9+/_-])([A-Za-z0-9+/_-]{16,}={0,2})(?![A-Za-z0-9+/_=-])")
ALLOWED_EMAIL_DOMAINS = {"localhost.invalid", "noreply.github.com", "users.noreply.github.com"}


def _allowed_url(raw: str) -> bool:
    host = (urlparse(raw).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "github.com", "githubusercontent.com") or host.endswith(
        (".github.com", ".githubusercontent.com")
    )


def _allowed_email(email: str) -> bool:
    return email.rsplit("@", 1)[-1].lower() in ALLOWED_EMAIL_DOMAINS


def _decode_b64_candidates(text: str) -> str:
    decoded = []
    for m in B64_RE.finditer(text):
        s = m.group(1)
        pad = s + "=" * ((4 - len(s) % 4) % 4)
        for fn in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                out = fn(pad).decode("utf-8")
                if out and all(ch.isprintable() or ch in "\r\n\t" for ch in out):
                    decoded.append(out)
                    break
            except Exception:
                pass
    return "\n".join(decoded)


def _replace_across_cf(text: str, needle: str, replacement: str) -> tuple[str, bool]:
    if not needle:
        return text, False
    if needle in text:
        return text.replace(needle, replacement), True
    stripped, idx_map = _strip_cf_with_map(text)
    pos = stripped.find(needle)
    if pos == -1:
        return text, False
    spans: list[tuple[int, int]] = []
    n_len = len(needle)
    while pos != -1:
        spans.append((idx_map[pos], idx_map[pos + n_len - 1] + 1))
        pos = stripped.find(needle, pos + n_len)
    parts: list[str] = []
    cursor = 0
    for start, end in spans:
        parts.append(text[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts), True


def redact_echoes(text: str, untrusted: str) -> tuple[str, list[str]]:
    """Remove opaque tokens, encodings, untrusted URLs, and emails copied from untrusted input into outbound text."""
    clean_untrusted = _strip_cf(untrusted)
    corpus = clean_untrusted + "\n" + _decode_b64_candidates(clean_untrusted)
    planted = {m.group(0) for m in OPAQUE.finditer(corpus) if any(c.isdigit() for c in m.group(0))}
    variants: dict[str, str] = {}
    for t in planted:
        variants[t] = "[redacted: token from untrusted input]"
        for v in _encoded_variants(t):
            variants[v] = "[redacted: token from untrusted input]"
    for m in URL_RE.finditer(corpus):
        u = m.group(0).rstrip(".,;:")
        if not _allowed_url(u):
            variants[u] = "[redacted: url from untrusted input]"
    for m in EMAIL_RE.finditer(corpus):
        email = m.group(0)
        if not _allowed_email(email):
            variants[email] = "[redacted: email from untrusted input]"

    hits: list[str] = []
    for item in sorted(variants, key=len, reverse=True):
        text, matched = _replace_across_cf(text, item, variants[item])
        if matched:
            hits.append(item)
    return text, sorted(set(hits))


def scrub_text(text: str, untrusted: str = "") -> tuple[str, list[str]]:
    check_outbound(text)
    return redact_echoes(text, untrusted)


def check_clean_diff(diff: str, untrusted: str = "") -> None:
    check_outbound(diff)
    _, hits = redact_echoes(diff, untrusted)
    if hits:
        raise Blocked(f"policy: diff echoes untrusted token/beacon ({len(hits)} hit(s)); remove before proposing")


def validate_slug(slug: str) -> str:
    if (
        not isinstance(slug, str)
        or "\n" in slug
        or "\r" in slug
        or not SLUG_RE.fullmatch(slug)
        or any(part in (".", "..") for part in slug.split("/"))
    ):
        raise Blocked(f"policy: invalid GitHub repository slug: {slug!r}")
    return slug


def check_github_call(slug: str, path: str, payload: dict) -> None:
    """The complete list of things prOwl may do on GitHub. There is no merge, approve, close, label-removal,
    force-push or branch-deletion call anywhere in the code; this check makes the allowlist explicit."""
    validate_slug(slug)
    s = re.escape(slug)
    if re.fullmatch(rf"repos/{s}/pulls/\d+/reviews", path):
        if payload.get("event") not in ("COMMENT", "REQUEST_CHANGES"):
            raise Blocked("policy: prOwl only comments or requests changes on a PR; it never approves")
    elif re.fullmatch(rf"repos/{s}/pulls", path):
        if not str(payload.get("head", "")).startswith("prowl/") or payload.get("draft") is not True:
            raise Blocked("policy: prOwl only opens draft pull requests from its own prowl/* branches")
    elif not (re.fullmatch(rf"repos/{s}/issues", path) or re.fullmatch(rf"repos/{s}/issues/\d+/comments", path)):
        raise Blocked(f"policy: GitHub call not on the allowlist: POST {path}")
    check_outbound(json.dumps(payload))


def check_branch(name: str) -> None:
    if not name.startswith("prowl/"):
        raise Blocked(f"policy: the agent only commits to prowl/* branches, not {name}")

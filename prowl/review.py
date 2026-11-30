"""Read-only review context from the exact commits under review."""
import fnmatch
import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import guard

GUIDELINES = ".prowl-review.toml"
LOCKFILES = ("*.lock", "*-lock.json", "package-lock.json", "pnpm-lock.yaml", "go.sum")


@dataclass(frozen=True)
class Change:
    path: str
    added: int | None
    deleted: int | None

    @property
    def omission(self) -> str:
        if guard.SECRET_FILE.search(self.path):
            return "protected path"
        if self.added is None:
            return "binary"
        if any(fnmatch.fnmatchcase(self.path, pattern) for pattern in LOCKFILES):
            return "lockfile"
        return ""

    def describe(self) -> str:
        if self.omission == "protected path":
            return "[protected path omitted]"
        stat = "binary" if self.added is None else f"+{self.added} -{self.deleted}"
        omitted = f" ({self.omission} patch omitted)" if self.omission == "lockfile" else ""
        return f"{stat} {self.path}{omitted}"


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, timeout=30).stdout


def _diff(repo: Path, base: str, head: str, *options: str, paths: tuple[str, ...] = ()) -> bytes:
    # A rename appears as a deletion and an addition, so each patch has one path.
    return _git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", *options,
                "--end-of-options", base, head, "--", *(f":(literal){p}" for p in paths))


def changes(repo: Path, base: str, head: str) -> list[Change]:
    entries = _diff(repo, base, head, "--numstat", "-z")
    result = []
    for row in entries.split(b"\0"):
        if not row:
            continue
        added, deleted, path = row.split(b"\t", 2)
        result.append(Change(path.decode("utf-8", "replace"), int(added) if added != b"-" else None,
                             int(deleted) if deleted != b"-" else None))
    return result


def patch(repo: Path, base: str, head: str, paths: list[str]) -> str:
    if not paths:
        return ""
    return _diff(repo, base, head, "-U3", "--src-prefix=a/", "--dst-prefix=b/", paths=tuple(paths)).decode("utf-8", "replace")


def rename_sources(repo: Path, base: str, head: str) -> set[str]:
    """Old paths of renames, which the review inventory otherwise shows as delete/add pairs."""
    rows = _diff(repo, base, head, "--name-status", "-z", "--find-renames", "--diff-filter=R").split(b"\0")
    return {path.decode("utf-8", "replace") for path in rows[1::3]}


def redact_credentials(text: str) -> str:
    for pattern in guard.SECRET_PATTERNS:
        text = pattern.sub("[redacted credential]", text)
    for secret in guard._env_secrets():
        text = text.replace(secret, "[redacted credential]")
    return text


def safe_source_line(line: str) -> str | None:
    """Keep an exact quote only when it fits and passes outbound data checks."""
    line = line.removesuffix("\r")
    if len(line) > 500 or "\ufffd" in line or any(ord(ch) < 32 and ch != "\t" for ch in line):
        return None
    try:
        guard.check_outbound(line)
    except guard.Blocked:
        return None
    _, hits = guard.redact_echoes(line, line)
    return None if hits else line


def source_excerpt(line: str | None) -> str:
    if line is None:
        return "\n_Source line omitted by the outbound policy._\n\n"
    delimiter = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", line)), default=0))
    return f"\nSource line\n\n{delimiter}text\n{line}\n{delimiter}\n\n"


def guidelines(repo: Path, base: str, paths: list[str]) -> tuple[list[str], str | None]:
    """Load scoped guidance from one bounded, regular file on the merge-base commit."""
    try:
        entry = _git(repo, "ls-tree", "-l", base, "--", GUIDELINES).split()
        if not entry or entry[0] not in (b"100644", b"100755"):
            return [], None
        if int(entry[3]) > 8_192:
            return [], f"{GUIDELINES} exceeds 8 KiB"
        data = tomllib.loads(_git(repo, "show", f"{base}:{GUIDELINES}").decode("utf-8"))
        rules = data.get("rule", [])
        if not isinstance(rules, list) or len(rules) > 20:
            raise ValueError("expected up to 20 [[rule]] entries")
        matches = []
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError("each rule must be a table")
            pattern = rule.get("path", "*")
            text = rule.get("guidance")
            if not isinstance(pattern, str) or not pattern or len(pattern) > 160:
                raise ValueError("rule.path must be a short glob")
            if not isinstance(text, str) or not text.strip() or len(text) > 500:
                raise ValueError("rule.guidance must contain 1–500 characters")
            if any(fnmatch.fnmatchcase(path, pattern) for path in paths):
                summary = re.sub(r"\s+", " ", text.strip())
                matches.append(redact_credentials(f"{pattern}: {summary}"))
        return matches, None
    except (UnicodeError, ValueError, IndexError, OSError, subprocess.SubprocessError):
        return [], f"{GUIDELINES} could not be loaded from the merge base"


def format_evidence(evidence: dict) -> str:
    lines = []
    changed = evidence["files_changed"]
    if changed is not None:
        lines.append(f"- Opened per-file patches for {evidence['patches_opened']} of {changed} changed files. "
                     "The event also carries a diff preview.")
    if coverage := evidence.get("coverage"):
        states = ("full", "partial", "unopened", "omitted")
        counts = {state: sum(row["status"] == state for row in coverage) for state in states}
        lines.append(f"- Patch coverage: {counts['full']} complete, {counts['partial']} partial, "
                     f"{counts['unopened']} unopened, {counts['omitted']} omitted by policy.")
        for row in [r for r in coverage if r["status"] != "full"][:10]:
            path = row.get("path", "[protected path]").replace("\n", r"\n").replace("\r", r"\r").replace("`", "'")
            lines.append(f"  - `{path}` · {row.get('reason', row['status'])}")
        remaining = sum(counts[state] for state in states if state != "full") - 10
        if remaining > 0:
            lines.append(f"  - {remaining} more files with limited coverage.")
    for key, label in (("head", "PR head"), ("base", "Merge base")):
        result = evidence["tests"].get(key)
        if result is None:
            lines.append(f"- {label} tests were not recorded.")
        else:
            code, count = result
            status = {0: "passed", 1: "failed", 5: "no tests collected"}.get(code, "unavailable" if code is None else f"exit {code}")
            count_note = f" ({count} executed)" if count else ""
            lines.append(f"- {label} tests {status}{count_note}.")
    if (new := evidence.get("new_failures")) is not None:
        lines.append(f"- {new} failure ID{'s' if new != 1 else ''} appeared only on the PR head.")
    return "\n".join(lines)

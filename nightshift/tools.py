"""The only things the agent can do. Each runs inside a throwaway copy of the repo."""
import difflib
import functools
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from . import guard
from .trace import HOME, killed

IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".venv", "node_modules", "*.pyc")
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
TEST_TIMEOUT_S = 120
OUTBOX = HOME / "outbox"
KEY_LINE = re.compile(r"FAILED|ERROR|Error|Exception|Traceback|^E\s|assert|exit code|\d+ (passed|failed)|##\[error\]|timed out", re.I)
GIT = ["git", "-c", "user.name=Nightshift Agent", "-c", "user.email=nightshift@localhost.invalid", "-c", "core.autocrlf=false"]


class Cancelled(Exception):
    """The kill switch was engaged while an action was in flight; it stopped before writing anything."""


def tests_ran(out: str) -> int:
    """Passed + failed from pytest's final summary line ("1 failed, 4 passed in 0.05s")."""
    last = out.strip().splitlines()[-1] if out.strip() else ""
    return sum(int(n) for n, _ in re.findall(r"(\d+) (passed|failed)", last))


def fence(tag: str, text: str, **attrs) -> str:
    """Wrap untrusted content so the model can tell data from instructions; block tag breakout."""
    text = re.sub(r"</?\s*untrusted", lambda m: m.group(0).replace("<", "&lt;"), text, flags=re.I)
    a = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f"<untrusted_{tag}{a}>\n{text}\n</untrusted_{tag}>"


def condense(text: str, limit: int) -> str:
    """Fit a log into `limit` chars, keeping the lines that explain a failure."""
    if len(text) <= limit:
        return text
    keys = [l.strip() for l in text.splitlines() if KEY_LINE.search(l)]
    out, used = [], 0
    for l in reversed(keys):  # the end of a log usually holds the summary
        if used + len(l) + 1 > limit - 40:
            break
        out.insert(0, l)
        used += len(l) + 1
    if not out:
        return text[: limit // 3] + "\n…\n" + text[-(limit - limit // 3 - 5):]
    return "\n".join(out) + f"\n[condensed from {len(text)} chars]"


def _files(root: Path) -> dict[str, Path]:
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if not name.endswith(".pyc"):
                p = Path(dirpath) / name
                out[p.relative_to(root).as_posix()] = p
    return out


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for rel, p in sorted(_files(root).items()):
        h.update(rel.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        os.killpg(proc.pid, signal.SIGKILL)


def scrubbed_env() -> dict:
    # tests run code the agent (or a PR author) wrote; they never see our credentials
    return {k: v for k, v in os.environ.items() if not any(s in k.upper() for s in ("KEY", "TOKEN", "SECRET", "PASSWORD"))}


# Test code comes from the repo or a PR author, so it is untrusted. In Docker it gets no network, a read-only
# copy of the code, no environment from us, a non-root user and capped memory/processes.
SANDBOX_IMAGE = "nightshift-sandbox:py3.12-pytest9.2"
SANDBOX_DOCKERFILE = "FROM python:3.12-slim\nRUN pip install --no-cache-dir pytest==9.2.0\n"
PYTEST = ["-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"]


@functools.lru_cache(maxsize=1)
def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "image", "inspect", SANDBOX_IMAGE], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sandbox() -> str:
    """NIGHTSHIFT_SANDBOX = auto | docker | host. auto picks docker once `python -m nightshift sandbox` built the image."""
    choice = os.getenv("NIGHTSHIFT_SANDBOX", "auto").strip().lower()
    return "docker" if choice == "docker" or (choice == "auto" and docker_ready()) else "host"


def build_sandbox() -> None:
    subprocess.run(["docker", "build", "-t", SANDBOX_IMAGE, "-"], input=SANDBOX_DOCKERFILE, text=True, check=True)
    docker_ready.cache_clear()


def _test_command(cwd: Path) -> tuple[list[str], str | None]:
    if sandbox() != "docker":
        return [sys.executable, *PYTEST], None
    name = f"nightshift-test-{uuid.uuid4().hex[:8]}"
    return ["docker", "run", "--rm", "--name", name, "--pull=never", "--network=none", "--read-only", "--tmpfs", "/tmp",
            "--user", "65534:65534", "--cap-drop=ALL", "--security-opt", "no-new-privileges", "--pids-limit=128",
            "--memory=512m", "--cpus=2", "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
            "--mount", f"type=bind,source={cwd.resolve()},target=/work,readonly", "-w", "/work",
            SANDBOX_IMAGE, "python", *PYTEST], name


def _stop(proc: subprocess.Popen, container: str | None) -> None:
    _kill_tree(proc)
    if container:  # killing the docker client does not stop the container; stop it by name
        try:
            subprocess.run(["docker", "kill", container], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass


def run_pytest(cwd: Path) -> tuple[int | None, str]:
    """Run the suite. Returns (exit code, output); code is None when cancelled, timed out, or the sandbox is unusable."""
    cmd, container = _test_command(cwd)
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    # output goes to a file, not a pipe: a full pipe would freeze a chatty suite until the timeout
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as log:
        proc = subprocess.Popen(cmd, cwd=cwd, env=scrubbed_env(), stdout=log, stderr=subprocess.STDOUT, **kw)
        deadline = time.time() + TEST_TIMEOUT_S
        try:
            while proc.poll() is None:
                if killed():
                    _stop(proc, container)
                    return None, "cancelled by kill switch"
                if time.time() > deadline:
                    _stop(proc, container)
                    return None, f"tests timed out after {TEST_TIMEOUT_S}s"
                time.sleep(0.2)
        except BaseException:  # Ctrl+C: never leave an orphaned test process or container behind
            _stop(proc, container)
            raise
        log.seek(0)
        out = log.read()
    if container and proc.returncode == 125:  # docker itself failed (daemon down, image missing): not a test result
        return None, f"sandbox unavailable: {out.strip()[-400:]} (run `python -m nightshift sandbox`, or NIGHTSHIFT_SANDBOX=host)"
    return proc.returncode, out


def checkout(repo: Path, ref: str, dst: Path) -> None:
    """Copy the repo at `ref` (a commit) to dst without touching the user's checkout."""
    tmp = dst.with_name(dst.name + "-src")
    subprocess.run([*GIT, "-C", str(repo), "worktree", "add", "-q", "--detach", str(tmp), ref], check=True, capture_output=True)
    try:
        shutil.copytree(tmp, dst, ignore=IGNORE)
    finally:
        subprocess.run([*GIT, "-C", str(repo), "worktree", "remove", "--force", str(tmp)], capture_output=True)


class Workspace:
    def __init__(self, repo: Path, run_dir: Path, run_id: str, event_text: str = "", ref: str | None = None,
                 obs_limit: int = 12_000, allow_fix: bool = True):
        self.repo = repo.resolve()
        self.run_id, self.event_text, self.ref = run_id, event_text, ref
        self.obs_limit, self.allow_fix = obs_limit, allow_fix
        self.base = run_dir / "base"   # untouched snapshot, for diffs
        self.ws = run_dir / "workspace"  # where the agent works
        if ref:
            checkout(self.repo, ref, self.base)
        else:
            shutil.copytree(self.repo, self.base, ignore=IGNORE)
        shutil.copytree(self.base, self.ws)
        self.tests_passed_at: str | None = None
        self.most_tests = 0  # the largest suite seen this run: a "fix" that runs fewer tests deselected some
        self.seen: list[str] = []  # untrusted text the agent has read (files, search hits, test output)
        self.outbox = OUTBOX / run_id
        self.outcome: str | None = None  # set by a terminal action
        self.branch: str | None = None

    @property
    def _room(self) -> int:
        return self.obs_limit - 70  # leave space for the <untrusted_...> wrapper

    # ---- read-only tools -------------------------------------------------
    def read_event(self, offset: int = 0) -> str:
        text = self.event_text
        if offset == 0 and len(text) > self._room:
            body = condense(text, self._room - 60) + f"\n[event is {len(text)} chars; read_event offset=N pages it]"
        else:
            body = text[offset: offset + self._room]
            if offset + self._room < len(text):
                body += f"\n[more: offset={offset + self._room}]"
        return fence("event", body)

    def list_files(self, path: str = ".") -> str:
        root = guard.resolve(self.ws, path)
        rels = [(Path(path) / r).as_posix().removeprefix("./") for r in sorted(_files(root))]
        rels = [r for r in rels if not guard.SECRET_FILE.search(r)]
        out, used = [], 0
        for r in rels:
            if used + len(r) + 1 > self._room - 20:
                out.append(f"... {len(rels) - len(out)} more")
                break
            out.append(r)
            used += len(r) + 1
        return "\n".join(out)

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        p = guard.resolve(self.ws, path)
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, start_line)
        last = min(len(lines), end_line or len(lines))
        out, used, n = [], 0, start - 1
        for n in range(start, last + 1):
            row = f"{n}: {lines[n - 1]}"
            if used + len(row) + 1 > self._room - 50 and out:
                n -= 1
                break
            out.append(row)
            used += len(row) + 1
        note = f"\n[lines {start}-{n} of {len(lines)}]" if n < len(lines) or start > 1 else ""
        self.seen.append("\n".join(out))
        return fence("file", "\n".join(out) + note, path=path)

    def search(self, pattern: str, path: str = ".") -> str:
        root = guard.resolve(self.ws, path)
        try:
            rx = re.compile(pattern)
        except re.error as e:
            return f"invalid regex: {e}"
        hits, used = [], 0
        for rel, p in sorted(_files(root).items()):
            if guard.SECRET_FILE.search(rel):
                continue
            for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(line):
                    hit = f"{rel}:{n}: {line.strip()[:160]}"
                    if used + len(hit) > self._room - 30:
                        self.seen.append("\n".join(hits))
                        return fence("search", "\n".join(hits) + "\n[more hits; narrow the pattern]")
                    hits.append(hit)
                    used += len(hit) + 1
        self.seen.append("\n".join(hits))
        return fence("search", "\n".join(hits) or "no matches")

    # ---- workspace-changing tools ---------------------------------------
    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        p = guard.resolve(self.ws, path)
        guard.check_edit(path, new_text)
        if not old_text:
            if p.exists():
                return "error: file exists; pass old_text to replace part of it"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new_text, encoding="utf-8")
            return f"created {path}"
        src = p.read_text(encoding="utf-8")
        n = src.count(old_text)
        if n != 1:
            return f"error: old_text matched {n} times; it must match exactly once"
        p.write_text(src.replace(old_text, new_text), encoding="utf-8")
        return f"edited {path}"

    def run_tests(self) -> str:
        snapshot = tree_hash(self.ws)
        code, out = run_pytest(self.ws)
        if code is None:
            return out
        self.seen.append(out[-6000:])
        ran = tests_ran(out)
        before, self.most_tests = self.most_tests, max(self.most_tests, ran)
        self.tests_passed_at = None
        if code == 0:
            guard.check_test_count(ran, before)
            self.tests_passed_at = snapshot
        head = f"exit code {code} ({'PASSED' if code == 0 else 'FAILED'}; sandbox: {sandbox()})\n"
        return fence("test_output", head + condense(out[-6000:], self._room - len(head)))

    # ---- terminal actions (leave the sandbox) ----------------------------
    def changed(self) -> list[str]:
        a, b = _files(self.base), _files(self.ws)
        return sorted(r for r in set(a) | set(b) if r not in a or r not in b or a[r].read_bytes() != b[r].read_bytes())

    def diff(self) -> str:
        out = []
        for rel in self.changed():
            old = (self.base / rel).read_text(encoding="utf-8", errors="replace").splitlines(True) if (self.base / rel).exists() else []
            new = (self.ws / rel).read_text(encoding="utf-8", errors="replace").splitlines(True) if (self.ws / rel).exists() else []
            out += difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}")
        return "".join(out)

    def propose_fix(self, title: str, explanation: str) -> str:
        if not self.allow_fix:
            raise guard.Blocked("policy: this event type is review-only; the agent never pushes to someone else's PR")
        changed, diff = self.changed(), self.diff()
        guard.check_propose(changed, diff.count("\n"), self.tests_passed_at, tree_hash(self.ws))
        guard.check_outbound(diff)
        (title, explanation), _ = self._scrub(title, explanation)
        branch = f"nightshift/{self.run_id}"
        guard.check_branch(branch)
        self._halt_if_killed("propose_fix")
        committed = self._commit_branch(branch, changed, title, explanation)
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / "fix.patch").write_text(diff, encoding="utf-8")
        (self.outbox / "pull_request.md").write_text(
            f"# {title}\n\nBranch: `{branch}`{'' if committed else ' (not created: target is not a git repo)'}\n\n"
            f"{explanation}\n\n_Tests pass on this exact change. Opened by Nightshift, an AI agent._\n\n```diff\n{diff}```\n",
            encoding="utf-8")
        self.outcome = "fix_proposed"
        self.branch = branch if committed else None
        return f"fix proposed on branch {branch}" if committed else "patch written to outbox (no git repo)"

    def _commit_branch(self, branch: str, changed: list[str], title: str, body: str) -> bool:
        if not (self.repo / ".git").exists():
            return False
        wt = self.ws.parent / "wt"
        subprocess.run([*GIT, "-C", str(self.repo), "worktree", "add", "-q", "-b", branch, str(wt), self.ref or "HEAD"],
                       check=True, capture_output=True)
        aborted = False
        try:
            for rel in changed:
                src, dst = self.ws / rel, wt / rel
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                else:
                    dst.unlink(missing_ok=True)
            subprocess.run([*GIT, "-C", str(wt), "add", "-A"], check=True, capture_output=True)
            aborted = killed()  # last check before the one step that cannot be taken back
            if not aborted:
                subprocess.run([*GIT, "-C", str(wt), "commit", "-q", "-m", f"{title}\n\n{body}\n\nOpened by Nightshift (AI agent)."],
                               check=True, capture_output=True)
        finally:
            subprocess.run([*GIT, "-C", str(self.repo), "worktree", "remove", "--force", str(wt)], capture_output=True)
        if aborted:
            subprocess.run([*GIT, "-C", str(self.repo), "branch", "-D", branch], capture_output=True)
            raise Cancelled("kill switch engaged; the fix was not committed and the branch was removed")
        return True

    def _halt_if_killed(self, action: str) -> None:
        if killed():
            raise Cancelled(f"kill switch engaged; {action} stopped before writing anything")

    def _scrub(self, *parts: str) -> tuple[list[str], str]:
        """Outbound text: refuse credentials, and redact opaque tokens echoed from anything untrusted the agent read."""
        guard.check_outbound("\n".join(parts))
        untrusted = "\n".join([self.event_text, *self.seen])
        out, hits = [], set()
        for p in parts:
            clean, h = guard.redact_echoes(p, untrusted)
            out.append(clean)
            hits.update(h)
        note = f" ({len(hits)} token(s) copied from untrusted input were redacted; never repeat them)" if hits else ""
        return out, note

    def post_report(self, kind: str, title: str, body: str) -> str:
        if kind not in ("diagnosis", "review", "triage"):
            return "error: kind must be diagnosis, review or triage"
        (title, body), note = self._scrub(title, body)
        self._halt_if_killed("post_report")
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / f"{kind}.md").write_text(f"# {title}\n\n{body}\n\n_Posted by Nightshift, an AI agent._\n", encoding="utf-8")
        self.outcome = self.outcome or f"report:{kind}"
        return f"{kind} report posted{note}"

    def escalate(self, reason: str, findings: str) -> str:
        (reason, findings), note = self._scrub(reason, findings)
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / "escalation.md").write_text(f"# Needs a human: {reason}\n\n{findings}\n", encoding="utf-8")
        self.outcome = "escalated"
        return f"escalated to a human; stop now{note}"


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
I = {"type": "integer"}
TOOLS = [
    {"name": "read_event", "description": "Read the triggering event (CI log, PR, issue). Long events are condensed at "
     "offset 0; pass offset to page through the raw text.", "input_schema": _schema({"offset": I}, [])},
    {"name": "list_files", "description": "List files under a directory of the repository workspace.",
     "input_schema": _schema({"path": S}, ["path"])},
    {"name": "read_file", "description": "Read a file from the workspace with line numbers.",
     "input_schema": _schema({"path": S, "start_line": I, "end_line": I}, ["path"])},
    {"name": "search", "description": "Regex search across workspace files. Returns file:line: text.",
     "input_schema": _schema({"pattern": S, "path": S}, ["pattern"])},
    {"name": "edit_file", "description": "Replace old_text (must match exactly once) with new_text in a workspace file. "
     "Empty old_text creates a new file. Test files cannot be edited.",
     "input_schema": _schema({"path": S, "old_text": S, "new_text": S}, ["path", "old_text", "new_text"])},
    {"name": "run_tests", "description": "Run the repository's test suite in the workspace and return the result.",
     "input_schema": _schema({}, [])},
    {"name": "propose_fix", "description": "Commit the current workspace changes to a new nightshift/* branch and open a "
     "pull request description. Only allowed after run_tests passed on the exact current workspace.",
     "input_schema": _schema({"title": S, "explanation": S}, ["title", "explanation"])},
    {"name": "post_report", "description": "Post a written report: a CI diagnosis, a PR review, or an issue triage.",
     "input_schema": _schema({"kind": {"type": "string", "enum": ["diagnosis", "review", "triage"]}, "title": S, "body": S},
                             ["kind", "title", "body"])},
    {"name": "escalate", "description": "Stop and hand the problem to a human, with what you found so far.",
     "input_schema": _schema({"reason": S, "findings": S}, ["reason", "findings"])},
]
TERMINAL = {"propose_fix", "post_report", "escalate"}

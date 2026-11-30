"""The only things the agent can do. Each runs inside a throwaway copy of the repo."""
import ast
import codecs
import ctypes
import difflib
import functools
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from . import guard, review
from .trace import HOME, ROOT, Cancelled, assert_live, is_live, killed  # noqa: F401 (re-exported)

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
_SAFE_EXAMPLES = {".env.example", ".env.sample", ".env.template"}
_SECRET_DIRS = {".aws", ".ssh", ".gnupg"}
TEST_TIMEOUT_S = 120
OUTBOX = HOME / "outbox"
KEY_LINE = re.compile(r"FAILED|ERROR|Error|Exception|Traceback|^E\s|assert|exit code|\d+ (passed|failed)|##\[error\]|timed out", re.I)
GIT = ["git", "-c", "user.name=prOwl Agent", "-c", "user.email=prowl@localhost.invalid", "-c", "core.autocrlf=false"]
FAILED = re.compile(r"^(?:FAILED|ERROR)\s+(?:collecting\s+)?([^\s:]+(?:::[^\s]+)*)", re.M)
_SUMMARY_COUNT = re.compile(r"\b(\d+)\s+(passed|failed|errors?|xfailed|xpassed)\b")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
VERDICT_TEXT = {"request_changes": "Request changes", "comment": "Comment", "approve": "Approve"}


def _copy_ignore(dirpath: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    parent_name = Path(dirpath).name
    for name in names:
        if name in SKIP_DIRS or name.lower() == ".git" or name in _SECRET_DIRS or name.endswith(".pyc"):
            ignored.add(name)
        elif name not in _SAFE_EXAMPLES and (
            guard.SECRET_FILE.search(name) or guard.SECRET_FILE.search(f"{parent_name}/{name}")
        ):
            ignored.add(name)
    return ignored


def _unlink_symlink(entry: Path) -> None:
    try:
        entry.unlink(missing_ok=True)
    except OSError:
        if os.name == "nt":
            entry.rmdir()
        else:
            raise


def _purge_unsafe_symlinks(dst: Path) -> int:
    root = dst.resolve()
    removed = 0
    for dirpath, dirnames, filenames in os.walk(dst, followlinks=False):
        for name in list(dirnames) + list(filenames):
            entry = Path(dirpath) / name
            if not entry.is_symlink():
                continue
            unsafe = False
            try:
                raw = os.readlink(entry)
                if os.path.isabs(raw):
                    unsafe = True
                else:
                    resolved = entry.resolve(strict=False)
                    if resolved != root and root not in resolved.parents:
                        unsafe = True
                    elif not resolved.exists():
                        unsafe = True
                    else:
                        rel = resolved.relative_to(root).as_posix()
                        rel_low = rel.lower()
                        if rel_low == ".git" or rel_low.startswith(".git/") or guard.SECRET_FILE.search(rel):
                            unsafe = True
            except (OSError, RuntimeError):
                unsafe = True
            if unsafe:
                _unlink_symlink(entry)
                if name in dirnames:
                    dirnames.remove(name)
                removed += 1
    return removed


def _copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=_copy_ignore, symlinks=True)
    _purge_unsafe_symlinks(dst)


_GO_FAIL = re.compile(r"^---\s+FAIL:\s+(\S+)", re.M)
_GO_PKG_FAIL = re.compile(r"^FAIL\t([^\s\[]+)", re.M)
_GO_INDIVIDUAL = re.compile(r"^---\s+(?:PASS|FAIL):", re.M)
_GO_PKG_LINE = re.compile(r"^(?:ok|FAIL)\s+\S+", re.M)
_NODE_FAIL = re.compile(r"^\s*(?:✖|×|not ok \d+ -)\s+(.+?)(?:\s+\(\d+(?:\.\d+)?m?s\))?$", re.M)
_JEST_FAIL = re.compile(r"^\s*●\s+(.+)$", re.M)
_VITEST_FILE_FAIL = re.compile(r"^\s*FAIL\s+(\S.+)$", re.M)
_NODE_TESTS_TOTAL = re.compile(r"^\s*ℹ\s+tests\s+(\d+)", re.M)
_NODE_TESTS_SKIPPED = re.compile(r"^\s*ℹ\s+skipped\s+(\d+)", re.M)
_TAP_TEST_LINE = re.compile(r"^(?:ok|not ok)\s+\d+\b", re.M)
_JEST_TESTS_LINE = re.compile(r"^\s*Tests:?\s+(.+)$", re.M)
_JEST_VITEST_COUNT = re.compile(r"\b(\d+)\s+(passed|failed)\b")


def failed_tests(out: str, junit_path: Path | None = None) -> set[str]:
    found = set(FAILED.findall(out))
    if not found:
        found = set(_GO_FAIL.findall(out))
    if not found:
        found = set(_GO_PKG_FAIL.findall(out))
    if not found:
        for rx in (_JEST_FAIL, _NODE_FAIL, _VITEST_FILE_FAIL):
            hits = {m.strip() for m in rx.findall(out) if m.strip()}
            if hits:
                found = hits
                break
    if not found and junit_path and junit_path.is_file():
        try:
            root = ET.fromstring(junit_path.read_text(encoding="utf-8", errors="replace"))
            for tc in root.iter("testcase"):
                if tc.find("failure") is not None or tc.find("error") is not None:
                    cls, name = tc.attrib.get("classname", ""), tc.attrib.get("name", "")
                    found.add(f"{cls}.{name}".strip(".") or "unknown")
        except ET.ParseError:
            pass
    return found


def _diff_path(header: str, prefix: str) -> str | None:
    path = header[4:].removesuffix("\t")
    if path.startswith('"') and path.endswith('"'):
        path = codecs.escape_decode(path[1:-1].encode("utf-8"))[0].decode("utf-8", "replace")
    return None if path == "/dev/null" else path.removeprefix(prefix)


def commentable_lines(diff: str, *, removed: dict[tuple[str, int], str | None] | None = None) -> dict[str, set[int]]:
    """For each file in a unified diff, the new-side line numbers a review comment can attach to
    (the lines inside its hunks, context included). Fill requested old-side deletions with exact text."""
    out: dict[str, set[int]] = {}
    path = old_path = None
    old_line = old_left = new_left = 0
    for line in diff.split("\n"):
        if old_left or new_left:
            if removed is not None and old_path and line.startswith("-") and (old_path, old_line) in removed:
                removed[old_path, old_line] = line[1:]
            if line.startswith((" ", "-")):
                old_line += 1
                old_left -= 1
            new_left -= int(line.startswith((" ", "+")))
            continue
        if line.startswith("diff --git "):
            path = old_path = None
        elif line.startswith("--- ") and removed is not None:
            old_path = _diff_path(line, "a/")
        elif line.startswith("+++ "):
            path = _diff_path(line, "b/")
            if path:
                out.setdefault(path, set())
        elif m := HUNK.match(line):
            old_line, start = int(m.group(1)), int(m.group(3))
            old_left, new_left = int(m.group(2) or "1"), int(m.group(4) or "1")
            if path:
                out[path].update(range(start, start + new_left))
    return out


def tests_ran(out: str, junit_path: Path | None = None) -> int:
    """Count executed tests (excluding skipped) from pytest, Node, Go, or JUnit XML."""
    for line in reversed(out.splitlines()):
        matches = _SUMMARY_COUNT.findall(line)
        if matches and (" in " in line or line.strip().startswith("=")):
            # pytest subtests: each failing subtest is reported as "failed" on top of its parent test, which is
            # already counted, so a fix that makes subtests pass would look like it removed tests. Count tests only.
            sub_failures = len(re.findall(r"^SUB(?:FAILED|ERROR)\b", out, re.M))
            return max(0, sum(int(n) for n, _ in matches) - sub_failures)
    for line in reversed(_JEST_TESTS_LINE.findall(out)):
        matches = _JEST_VITEST_COUNT.findall(line)
        if matches:
            return sum(int(n) for n, _ in matches)
    if m := _NODE_TESTS_TOTAL.search(out):
        total = int(m.group(1))
        skipped = int(s.group(1)) if (s := _NODE_TESTS_SKIPPED.search(out)) else 0
        return max(0, total - skipped)
    if go_indiv := _GO_INDIVIDUAL.findall(out):
        return len(go_indiv)
    if go_pkg := _GO_PKG_LINE.findall(out):
        return len(go_pkg)
    if tap := _TAP_TEST_LINE.findall(out):
        return len(tap)
    if junit_path and junit_path.is_file():
        try:
            root = ET.fromstring(junit_path.read_text(encoding="utf-8", errors="replace"))
            suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
            total = sum(int(s.attrib.get("tests", 0)) - int(s.attrib.get("skipped", 0)) for s in suites)
            if total > 0:
                return max(0, total)
        except (ET.ParseError, ValueError):
            pass
    return 0


def fence(tag: str, text: str, **attrs) -> str:
    """Wrap untrusted content so the model can tell data from instructions; block tag breakout."""
    text = re.sub(r"</?\s*untrusted", lambda m: m.group(0).replace("<", "&lt;"), text, flags=re.I)
    a = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f"<untrusted_{tag}{a}>\n{text}\n</untrusted_{tag}>"


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _utf8_clip(text: str, limit: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    if limit <= 3:
        return ""
    return raw[: limit - 3].decode("utf-8", "ignore") + "..."


def condense(text: str, limit: int) -> str:
    """Fit a log into `limit` UTF-8 bytes, keeping the lines that explain a failure."""
    if _utf8_len(text) <= limit:
        return text
    keys = [l.strip() for l in text.splitlines() if KEY_LINE.search(l)]
    out, used = [], 0
    for l in reversed(keys):  # the end of a log usually holds the summary
        need = _utf8_len(l) + 1
        if used + need > limit - 40:
            break
        out.insert(0, l)
        used += need
    if not out:
        half = max(1, limit // 3)
        head = _utf8_clip(text, half).removesuffix("...")
        tail_budget = max(1, limit - _utf8_len(head) - 5)
        tail = text.encode("utf-8")[-tail_budget:].decode("utf-8", "ignore")
        return head + "\n…\n" + tail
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


def _win_assign_job(proc: subprocess.Popen):
    if os.name != "nt":
        return None
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k32.CreateJobObjectW.restype = ctypes.c_void_p
        k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.SetInformationJobObject.restype = ctypes.c_int
        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.AssignProcessToJobObject.restype = ctypes.c_int
        k32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.TerminateJobObject.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int

        job = k32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError()

        class _BASIC(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32),
            ]

        class _IO(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class _EXT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BASIC),
                ("IoInfo", _IO),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = _EXT()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            err = ctypes.WinError()
            k32.CloseHandle(job)
            raise err
        handle = getattr(proc, "_handle", None)
        if not handle or not k32.AssignProcessToJobObject(job, int(handle)):
            err = ctypes.WinError()
            k32.CloseHandle(job)
            raise err
        return job
    except OSError:
        return None


def _close_win_job(job) -> None:
    if job and os.name == "nt":
        try:
            ctypes.windll.kernel32.CloseHandle(job)
        except OSError:
            pass


def _kill_tree(proc: subprocess.Popen, job=None) -> None:
    if os.name == "nt":
        if job:
            try:
                k32 = ctypes.windll.kernel32
                k32.TerminateJobObject(job, 1)
                return
            except OSError:
                pass
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass


_ENV_ALLOW = {
    "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "NO_COLOR", "FORCE_COLOR", "CI",
    "PYTHONUTF8", "PYTHONIOENCODING", "PYTHONDONTWRITEBYTECODE", "VIRTUAL_ENV", "CONDA_PREFIX",
    "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "OS", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
}


def scrubbed_env(home_dir: Path | None = None) -> dict[str, str]:
    # Strict allowlist: untrusted test code never sees credentials or host user config directories
    env = {
        k: v for k, v in os.environ.items()
        if k.upper() in _ENV_ALLOW or k in ("ProgramFiles", "ProgramFiles(x86)", "CommonProgramFiles")
    }
    iso = str(home_dir or Path(tempfile.gettempdir()))
    for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "TMP", "TEMP", "TMPDIR"):
        env[k] = iso
    return env


@functools.lru_cache(maxsize=1)
def graphify_cmd() -> tuple[str, ...] | None:
    """Graphify (Agentware partner): a local code graph built with tree-sitter. No model, no network, and it parses the
    code without running it. Optional: `pip install graphifyy` turns on Graphify; otherwise stdlib ast is used."""
    import importlib.util
    if importlib.util.find_spec("graphify"):
        return (sys.executable, "-m", "graphify")
    exe = shutil.which("graphify")
    return (exe,) if exe else None


def detect_runner_label(repo_dir: Path) -> str:
    """Best-effort label for the repository's primary test runner command."""
    has_py = any(repo_dir.glob("requirements*.txt")) or (repo_dir / "pyproject.toml").is_file()
    if (repo_dir / "package-lock.json").is_file() and (repo_dir / "package.json").is_file() and not has_py:
        return "npm test"
    if (repo_dir / "go.mod").is_file() and not has_py:
        return "go test -v ./..."
    return "python -m pytest -q"


def _ast_matches_symbol(node: ast.AST, parts: list[str]) -> bool:
    target = parts[-1]
    if isinstance(node, ast.Name):
        return len(parts) == 1 and node.id == target
    if isinstance(node, ast.Attribute):
        if node.attr != target:
            return False
        if len(parts) == 1:
            return True
        owner = node.value
        return isinstance(owner, ast.Name) and owner.id == parts[-2]
    return False


def _ast_who_uses(root: Path, symbol: str) -> str:
    """Zero-dependency Python AST fallback for who_uses when Graphify is unavailable."""
    parts = symbol.split(".")
    target = parts[-1]
    hits: list[str] = []
    seen_lines: set[tuple[str, int]] = set()
    scanned = 0
    for rel, p in sorted(_files(root).items()):
        if not rel.endswith(".py") or guard.SECRET_FILE.search(rel):
            continue
        scanned += 1
        if scanned > 500:
            hits.append("[ast scan capped at 500 Python files]")
            break
        try:
            if p.stat().st_size > 512_000:
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src, filename=rel)
        except (OSError, SyntaxError, RecursionError, ValueError):
            continue
        lines = src.splitlines()

        def add_hit(lineno: int, tag: str) -> None:
            if (rel, lineno) in seen_lines or lineno < 1 or lineno > len(lines):
                return
            seen_lines.add((rel, lineno))
            hits.append(f"{rel}:{lineno} ({tag}): {lines[lineno - 1].strip()[:140]}")

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == target:
                add_hit(node.lineno, "definition")
            if isinstance(node, ast.ClassDef) and any(_ast_matches_symbol(b, parts) for b in node.bases):
                add_hit(node.lineno, "subclass")
            elif isinstance(node, ast.Call) and _ast_matches_symbol(node.func, parts):
                add_hit(node.lineno, "call")
            elif isinstance(node, ast.Attribute) and _ast_matches_symbol(node, parts):
                add_hit(node.lineno, "reference")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if (len(parts) == 1 and any(a.name == target for a in node.names)) or (
                    mod == symbol or mod.endswith("." + symbol)
                ):
                    add_hit(node.lineno, "import")
            elif isinstance(node, ast.Import) and len(parts) == 1:
                if any(a.name == target or a.name.endswith("." + target) for a in node.names):
                    add_hit(node.lineno, "import")
        if len(hits) >= 60:
            hits.append("[more references omitted; narrow the symbol]")
            break
    if not hits:
        return (f"no function, class or module named {symbol} in this run's code. Use the bare name (line_total, "
                f"Order) or Class.method (Order.total)")
    return "\n".join(hits)


def _run_killable(cmd: list[str], cwd: Path, timeout: int, run_epoch: int | None = None,
                  *, extra_env: dict[str, str] | None = None) -> tuple[int | None, str]:
    """A helper process that the kill switch stops within ~10 ms. Returns (exit code or None if stopped, output)."""
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryDirectory(prefix="prowl-helper-") as home, tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as log:
        env = scrubbed_env(Path(home))
        if extra_env:
            env.update(extra_env)
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, **kw)
        job = _win_assign_job(proc)
        deadline = time.time() + timeout
        try:
            while proc.poll() is None:
                if not is_live(run_epoch) or time.time() > deadline:
                    _kill_tree(proc, job=job)
                    try:
                        proc.wait(timeout=2)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    return None, "cancelled by kill switch" if not is_live(run_epoch) else f"timed out after {timeout}s"
                time.sleep(0.01)
        except BaseException:
            _kill_tree(proc, job=job)
            try:
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
            raise
        finally:
            _close_win_job(job)
        log.seek(0)
        return proc.returncode, log.read()


# Test code comes from the repo or a PR author, so it is untrusted. It runs in the strongest sandbox available:
#   docker: no network, the code mounted read-only, none of our environment, a non-root user without capabilities,
#           capped memory and processes (`python -m prowl sandbox` builds the image; then it is used automatically)
#   netns:  Linux without Docker: bwrap (preferred) or unshare user + network namespace
#   host:   a plain subprocess (refused when PROWL_SANDBOX_STRICT=1)
# Every mode strips our secrets from the environment (scrubbed_env).
SANDBOX_IMAGE = "prowl-sandbox:py3.12-pytest9.2"
SANDBOX_DOCKERFILE = "FROM python:3.12-slim\nRUN pip install --no-cache-dir pytest==9.2.0\n"
PYTEST = ["-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"]
NETNS = ["unshare", "--user", "--map-root-user", "--net"]


_DOCKER: dict = {}


def image_present(tag: str) -> bool:
    # `docker image ls -q`, not `docker image inspect`: on Docker Desktop 29 inspect intermittently says "No such
    # image" for a tagged image that `ls` lists and `run` starts, which silently dropped prOwl to the host sandbox
    r = subprocess.run(["docker", "image", "ls", "-q", tag], capture_output=True, text=True, timeout=20)
    return r.returncode == 0 and bool(r.stdout.strip())


def docker_ready() -> bool:
    """True once the sandbox image is seen. A miss is re-checked after 30 s: Docker Desktop can briefly answer
    "no such image" while it settles, and a cached miss would run every test on the host for the whole watch."""
    now = time.monotonic()
    if _DOCKER.get("ok") or now - _DOCKER.get("at", float("-inf")) < 30:
        return bool(_DOCKER.get("ok"))
    ok = False
    if shutil.which("docker"):
        try:
            ok = image_present(SANDBOX_IMAGE)
        except (OSError, subprocess.TimeoutExpired):
            ok = False
    _DOCKER.update(ok=ok, at=now)
    return ok


docker_ready.cache_clear = _DOCKER.clear  # same reset hook the lru_cache version had


@functools.lru_cache(maxsize=1)
def bwrap_ready() -> bool:
    if not (sys.platform.startswith("linux") and shutil.which("bwrap")):
        return False
    try:
        r = subprocess.run(
            ["bwrap", "--unshare-net", "--unshare-pid", "--die-with-parent", "--ro-bind", "/", "/",
             "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "true"],
            capture_output=True, timeout=10,
        )
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@functools.lru_cache(maxsize=1)
def netns_ready() -> bool:
    if not (sys.platform.startswith("linux") and shutil.which("unshare")):
        return False
    try:
        return subprocess.run([*NETNS, "true"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sandbox() -> str:
    """PROWL_SANDBOX = auto | docker | netns | host. auto: docker once the image is built, else netns where Linux
    allows it, else host. Naming docker or netns means that sandbox or none: if it is unavailable, tests do not run."""
    choice = os.getenv("PROWL_SANDBOX", "auto").strip().lower()
    if choice in ("docker", "netns", "host"):
        return choice
    return "docker" if docker_ready() else ("netns" if (bwrap_ready() or netns_ready()) else "host")


def build_sandbox() -> None:
    subprocess.run(["docker", "build", "-t", SANDBOX_IMAGE, "-"], input=SANDBOX_DOCKERFILE, text=True, check=True)
    docker_ready.cache_clear()


def _container_user() -> str:
    """Never root inside the container. The caller's own uid can read the mounted code even when its folders are
    private (mode 0700); when the caller is root, or on Windows/macOS Docker, use nobody (65534)."""
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return f"{uid}:{os.getgid()}" if uid != 0 else "65534:65534"


def _lockfile_spec(trusted_base: Path | None) -> tuple[str, dict[str, bytes]]:
    """Inspect only a trusted base directory for dependency manifests and compute a cached image tag."""
    if not trusted_base or not trusted_base.is_dir():
        return SANDBOX_IMAGE, {}
    files: dict[str, bytes] = {}
    for p in sorted(trusted_base.glob("requirements*.txt")):
        if p.is_file() and not p.is_symlink():
            files[p.name] = p.read_bytes()
    pp = trusted_base / "pyproject.toml"
    if pp.is_file() and not pp.is_symlink():
        try:
            data = tomllib.loads(pp.read_text(encoding="utf-8", errors="replace"))
            proj = data.get("project") or {}
            deps = [str(d) for d in proj.get("dependencies") or []]
            deps += [str(d) for group in (proj.get("optional-dependencies") or {}).values() for d in group]
            if deps:
                # install the declared dependencies, not the project: `pip install .` needs the source tree (and the
                # build backend's files), which the image build does not have
                files["requirements-pyproject.txt"] = ("\n".join(deps) + "\n").encode("utf-8")
        except (ValueError, OSError):
            pass
    if (trusted_base / "package-lock.json").is_file():
        pj = trusted_base / "package.json"  # npm ci refuses to run without it
        if pj.is_file() and not pj.is_symlink():
            files["package.json"] = pj.read_bytes()
    for name in ("package-lock.json", "go.mod"):
        f = trusted_base / name
        if f.is_file() and not f.is_symlink():
            files[name] = f.read_bytes()
    if "go.mod" in files:
        gs = trusted_base / "go.sum"
        if gs.is_file() and not gs.is_symlink():
            files["go.sum"] = gs.read_bytes()
    if not files:
        return SANDBOX_IMAGE, {}
    h = hashlib.sha256()
    for name, raw in sorted(files.items()):
        h.update(name.encode("utf-8") + b"\0" + raw + b"\0")
    return f"prowl-env:{h.hexdigest()[:12]}", files


class ImageUnavailable(Exception):
    """The dependency image could not be built (or the build was stopped): the tests cannot run as the repo needs."""


_IMAGE_FAILED: dict[str, str] = {}


def _ensure_image(trusted_base: Path | None, run_epoch: int | None = None) -> tuple[str, str]:
    tag, files = _lockfile_spec(trusted_base)
    has_py = any(k.startswith("requirements") for k in files)
    runner = "node" if ("package-lock.json" in files and not has_py) else ("go" if ("go.mod" in files and not has_py) else "pytest")
    if tag == SANDBOX_IMAGE:
        return SANDBOX_IMAGE, "pytest"
    try:
        present = image_present(tag)
    except (OSError, subprocess.SubprocessError) as e:
        raise ImageUnavailable(f"sandbox unavailable: could not check test image {tag}: {e}") from e
    if present:
        return tag, runner
    if os.getenv("PROWL_DOCKER_AUTOBUILD", "1") == "0":
        raise ImageUnavailable(f"sandbox unavailable: test image {tag} is missing and PROWL_DOCKER_AUTOBUILD=0")
    if tag in _IMAGE_FAILED:  # deterministic: rebuilding on every poll would only burn minutes
        raise ImageUnavailable(_IMAGE_FAILED[tag])
    with tempfile.TemporaryDirectory(prefix="prowl-img-") as ctx_dir:
        ctx = Path(ctx_dir)
        for name, raw in files.items():
            (ctx / name).write_bytes(raw)
        if runner == "pytest":
            lines = ["FROM python:3.12-slim", "WORKDIR /deps"]
            for name in sorted(files):
                lines.append(f"COPY {name} /deps/{name}")
            lines.append("RUN pip install --no-cache-dir pytest==9.2.0")
            for name in sorted(k for k in files if k.startswith("requirements")):
                lines.append(f"RUN pip install --no-cache-dir -r /deps/{name}")
        elif runner == "node":
            lines = ["FROM node:22-slim", "WORKDIR /deps", "COPY package.json /deps/package.json",
                     "COPY package-lock.json /deps/package-lock.json",
                     "RUN npm ci --ignore-scripts"]
        else:
            lines = ["FROM golang:1.23-bookworm", "WORKDIR /deps", "ENV GOPATH=/go GOMODCACHE=/go/pkg/mod",
                     "COPY go.mod /deps/go.mod"]
            if "go.sum" in files:
                lines.append("COPY go.sum /deps/go.sum")
            lines.append("RUN go mod download && chmod -R a+rX /go")
        (ctx / "Dockerfile").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as build_log:
            proc = subprocess.Popen(["docker", "build", "-t", tag, str(ctx)], stdout=build_log, stderr=subprocess.STDOUT, **kw)
            job = _win_assign_job(proc)
            deadline = time.time() + 180
            try:
                while proc.poll() is None:
                    if not is_live(run_epoch):
                        _stop(proc, None, job=job)
                        raise ImageUnavailable("cancelled by kill switch")
                    if time.time() > deadline:
                        _stop(proc, None, job=job)
                        raise ImageUnavailable(f"sandbox unavailable: building the test image {tag} took over 180s")
                    time.sleep(0.01)
            except BaseException:
                _stop(proc, None, job=job)
                raise
            finally:
                _close_win_job(job)
            if proc.returncode != 0:
                build_log.seek(0)
                tail = build_log.read().strip()[-400:]
                _IMAGE_FAILED[tag] = (f"sandbox unavailable: could not build the test image {tag} with the repo's "
                                      f"dependencies, so its tests were not run: {tail}")
                raise ImageUnavailable(_IMAGE_FAILED[tag])
    return tag, runner


def _test_command(cwd: Path, out_dir: Path, run_epoch: int | None = None,
                  trusted_base: Path | None = None, home_dir: Path | None = None) -> tuple[list[str] | None, str | None]:
    mode = sandbox()
    if mode == "docker":
        if os.getenv("PROWL_SANDBOX_BASE_IMAGE_ONLY", "").strip() == "1":
            trusted_base = None
        tag, runner = _ensure_image(trusted_base, run_epoch=run_epoch)
        prefix = os.getenv("PROWL_TEST_CONTAINER_PREFIX", "prowl-test-")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}", prefix):
            prefix = "prowl-test-"
        name = f"{prefix}{uuid.uuid4().hex[:8]}"
        extra_env: list[str] = []
        if runner == "node":
            inner = ["npm", "test"]
            extra_env = ["-e", "NODE_PATH=/deps/node_modules", "-e", "PATH=/deps/node_modules/.bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"]
        elif runner == "go":
            inner = ["go", "test", "-v", "./..."]
            extra_env = ["-e", "GOCACHE=/tmp/gocache", "-e", "GOPATH=/go", "-e", "GOMODCACHE=/go/pkg/mod"]
        else:
            inner = ["python", *PYTEST, "--junitxml=/out/junit.xml"]
        work_src, out_src = str(cwd.resolve()), str(out_dir.resolve())
        for mount_path in (work_src, out_src):
            if "," in mount_path or '"' in mount_path:
                raise ImageUnavailable(f"sandbox unavailable: Docker mount path contains unsupported character: {mount_path}")
        return [
            "docker", "run", "--rm", "--name", name, "--pull=never", "--network=none", "--read-only", "--tmpfs", "/tmp",
            "--user", _container_user(), "--cap-drop=ALL", "--security-opt", "no-new-privileges", "--pids-limit=128",
            "--memory=512m", "--cpus=2", "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", *extra_env,
            "--mount", f"type=bind,source={work_src},target=/work,readonly",
            "--mount", f"type=bind,source={out_src},target=/out", "-w", "/work",
            tag, "sh", "-c", 'printf 1 > /out/.started; exec "$@"', "_", *inner,
        ], name
    junit = str(out_dir / "junit.xml")
    if mode == "netns":
        if bwrap_ready():
            cmd = ["bwrap", "--unshare-net", "--unshare-pid", "--die-with-parent", "--ro-bind", "/", "/",
                   "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--bind", str(out_dir), str(out_dir),
                   # the code may itself live under /tmp, which the empty tmpfs above would hide; read-only, as in Docker
                   "--ro-bind", str(cwd.resolve()), str(cwd.resolve()), "--chdir", str(cwd.resolve())]
            if home_dir is not None:
                cmd += ["--bind", str(home_dir), str(home_dir)]
            for cfg in (".config", ".ssh", ".aws", ".kube", ".gnupg"):
                p = Path.home() / cfg
                if p.exists():
                    cmd += ["--tmpfs", str(p)]
            env_file = ROOT / ".env"
            if env_file.is_file():
                cmd += ["--ro-bind", "/dev/null", str(env_file)]
            cmd += [sys.executable, *PYTEST, f"--junitxml={junit}"]
            return cmd, None
        return ([*NETNS, sys.executable, *PYTEST, f"--junitxml={junit}"] if netns_ready() else None), None
    return [sys.executable, *PYTEST, f"--junitxml={junit}"], None


def _stop(proc: subprocess.Popen, container: str | None, job=None) -> bool:
    _kill_tree(proc, job=job)
    try:
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not container:
        return True
    # Docker owns the container after its client exits. Explicit removal waits for daemon cleanup.
    deadline = time.monotonic() + 10
    absent_once = False
    try:
        while time.monotonic() < deadline:
            result = subprocess.run(["docker", "rm", "--force", container], capture_output=True, text=True,
                                    timeout=max(0.1, deadline - time.monotonic()))
            if result.returncode == 0:
                return True
            error = result.stderr.strip().lower()
            if "no such container" in error:
                if absent_once:
                    return True
                absent_once = True
            elif "removal" not in error or "in progress" not in error:
                break  # --rm can be removing the same container while we ask to remove it
            else:
                absent_once = False
            time.sleep(0.05)
        logging.getLogger(__name__).warning("Docker cleanup unconfirmed for %s", container)
    except (OSError, subprocess.TimeoutExpired) as e:
        logging.getLogger(__name__).warning("Docker cleanup unconfirmed for %s: %s", container, e)
    return False


def _run_suite(cwd: Path, run_epoch: int | None = None, untrusted: bool = False,
               trusted_base: Path | None = None, require_docker: bool = False) -> tuple[int | None, str, int, set[str]]:
    """Run the suite. Returns (exit code, output, tests_ran_count, failed_set); code is None on cancel/timeout/unusable."""
    if not is_live(run_epoch):
        return None, "cancelled by kill switch", 0, set()
    mode = sandbox()
    if require_docker and (mode != "docker" or not docker_ready()):
        return None, "sandbox unavailable: GitHub test runs need Docker (run `python -m prowl sandbox`)", 0, set()
    if os.getenv("PROWL_SANDBOX_STRICT", "").strip() == "1" and mode == "host":
        return None, "sandbox unavailable: PROWL_SANDBOX_STRICT=1 forbids host execution", 0, set()
    with tempfile.TemporaryDirectory(prefix="prowl-out-") as out_tmp, tempfile.TemporaryDirectory(prefix="prowl-home-") as home_tmp:
        out_dir, home_dir = Path(out_tmp), Path(home_tmp)
        if os.name != "nt":
            os.chmod(out_dir, 0o777)
        effective_trusted = None if (untrusted and trusted_base is None) else trusted_base
        try:
            cmd, container = _test_command(cwd, out_dir, run_epoch=run_epoch, trusted_base=effective_trusted, home_dir=home_dir)
        except ImageUnavailable as e:
            return None, str(e), 0, set()
        if cmd is None:
            return None, "sandbox unavailable: PROWL_SANDBOX=netns needs Linux with unprivileged user namespaces", 0, set()
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        env = os.environ.copy() if mode == "docker" else scrubbed_env(home_dir)
        # output goes to a file, not a pipe: a full pipe would freeze a chatty suite until the timeout
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as log:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, **kw)
            job = _win_assign_job(proc)
            deadline = time.time() + TEST_TIMEOUT_S
            try:
                while proc.poll() is None:
                    if not is_live(run_epoch):
                        removed = _stop(proc, container, job=job)
                        note = "" if removed else "; Docker cleanup unconfirmed"
                        return None, f"cancelled by kill switch{note}", 0, set()
                    if time.time() > deadline:
                        removed = _stop(proc, container, job=job)
                        note = "" if removed else "; Docker cleanup unconfirmed"
                        return None, f"tests timed out after {TEST_TIMEOUT_S}s{note}", 0, set()
                    time.sleep(0.01)
            except BaseException:  # Ctrl+C: never leave an orphaned test process or container behind
                _stop(proc, container, job=job)
                raise
            finally:
                _close_win_job(job)
            log.seek(0)
            out = log.read()
        started_flag = out_dir / ".started"
        junit_file = out_dir / "junit.xml"
        started = ((not started_flag.is_symlink() and started_flag.exists())
                   or (not junit_file.is_symlink() and junit_file.exists()))
        if container and proc.returncode == 125 and not started:  # docker itself failed: not a test result
            return None, f"sandbox unavailable: {out.strip()[-400:]} (run `python -m prowl sandbox`, or PROWL_SANDBOX=host)", 0, set()
        junit = out_dir / "junit.xml"
        if junit.is_symlink() or (junit.is_file() and junit.stat().st_size > 4_000_000):
            junit = None  # sandbox output is untrusted; never follow links back into the host
        return proc.returncode, out, tests_ran(out, junit), failed_tests(out, junit)


def run_pytest(cwd: Path, run_epoch: int | None = None, untrusted: bool = False,
               trusted_base: Path | None = None, require_docker: bool = False) -> tuple[int | None, str]:
    """Run the suite. Returns (exit code, output); code is None when cancelled, timed out, or the sandbox is unusable."""
    code, out, _, _ = _run_suite(cwd, run_epoch=run_epoch, untrusted=untrusted, trusted_base=trusted_base,
                                 require_docker=require_docker)
    return code, out


def checkout(repo: Path, ref: str, dst: Path) -> None:
    """Copy the repo at `ref` (a commit) to dst without touching the user's checkout."""
    tmp = dst.with_name(dst.name + "-src")
    subprocess.run([*GIT, "-C", str(repo), "worktree", "add", "-q", "--detach", str(tmp), ref], check=True, capture_output=True)
    try:
        _copy_tree(tmp, dst)
    finally:
        subprocess.run([*GIT, "-C", str(repo), "worktree", "remove", "--force", str(tmp)], capture_output=True)


def _extract_trusted_lockfiles(repo: Path, ref: str, dst: Path) -> Path | None:
    """Extract root regular-file dependency manifests from a trusted git commit without checking out symlinks."""
    if not (repo / ".git").exists():
        return None
    try:
        listing = subprocess.run([*GIT, "-C", str(repo), "ls-tree", ref], capture_output=True, text=True, check=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    wanted = []
    for line in listing.splitlines():
        parts = line.split(None, 3)
        if len(parts) != 4:
            continue
        mode, obj_type, _, name = parts
        if obj_type != "blob" or mode not in ("100644", "100755"):
            continue
        if name in ("pyproject.toml", "package.json", "package-lock.json", "go.mod", "go.sum") or (
            name.startswith("requirements") and name.endswith(".txt")
        ):
            wanted.append(name)
    if not wanted:
        return None
    dst.mkdir(parents=True, exist_ok=True)
    for name in wanted:
        try:
            raw = subprocess.run([*GIT, "-C", str(repo), "show", f"{ref}:{name}"], capture_output=True, check=True, timeout=15).stdout
            (dst / name).write_bytes(raw)
        except (OSError, subprocess.SubprocessError):
            pass
    return dst


class Workspace:
    def __init__(self, repo: Path, run_dir: Path, run_id: str, event_text: str = "", ref: str | None = None,
                 obs_limit: int = 12_000, allow_fix: bool = True, review_base: str | None = None,
                 run_epoch: int | None = None, untrusted_pr: bool = False, require_docker: bool = False,
                 allow_git_hooks: bool = False):
        """allow_fix=False is review mode (pull requests): propose_fix is refused, push_fixup is allowed.
        review_base is the commit the PR branched from, so line comments can be checked against the PR's diff."""
        self.repo = repo.resolve()
        self.run_id, self.event_text, self.ref = run_id, event_text, ref
        self.obs_limit, self.allow_fix, self.review_base = obs_limit, allow_fix, review_base
        self.run_epoch = run_epoch
        self.require_docker = require_docker
        self._allow_git_hooks = allow_git_hooks
        self._untrusted_exec = untrusted_pr or (not allow_fix)
        self.run_dir = run_dir
        self.base = run_dir / "base"   # untouched snapshot, for diffs
        self.ws = run_dir / "workspace"  # where the agent works
        if ref:
            checkout(self.repo, ref, self.base)
        else:
            _copy_tree(self.repo, self.base)
        _copy_tree(self.base, self.ws)
        if not self._untrusted_exec:
            self.trusted_base: Path | None = self.base
        elif review_base:
            self.trusted_base = _extract_trusted_lockfiles(self.repo, review_base, run_dir / "trusted_base")
        else:
            self.trusted_base = None
        self.tests_passed_at: str | None = None
        self.last_test: tuple[str, int, set[str]] | None = None  # (workspace hash, exit code, failed tests)
        self._baseline: tuple[int | None, set[str]] | None = None
        self._commentable: dict[str, set[int]] | None = None
        self._review_changes: dict[str, review.Change] | None = None
        self._review_patches: dict[str, tuple[int, list[tuple[int, int]]]] = {}
        self._review_base_tests: tuple[int | None, int, set[str]] | None = None
        self._review_head_tests: tuple[int | None, int, set[str]] | None = None
        self.most_tests = 0  # the largest suite seen this run: a "fix" that runs fewer tests deselected some
        self.seen: list[str] = []  # untrusted text the agent has read (files, search hits, test output)
        self.outbox = OUTBOX / run_id
        self.outcome: str | None = None  # set by a terminal action
        self.branch: str | None = None
        self.fixup_branch: str | None = None

    @property
    def _room(self) -> int:
        return self.obs_limit - 70  # leave space for the <untrusted_...> wrapper

    # ---- read-only tools -------------------------------------------------
    def read_event(self, offset: int = 0) -> str:
        text = self.event_text
        if offset == 0 and _utf8_len(text) > self._room:
            body = condense(text, max(64, self._room - 60)) + f"\n[event is {len(text)} chars; read_event offset=N pages it]"
        else:
            tail = text[offset: offset + self._room]
            if _utf8_len(tail) > self._room or offset + len(tail) < len(text):
                page = _utf8_clip(tail, max(16, self._room - 24)).removesuffix("...")
                body = page + f"\n[more: offset={offset + len(page)}]"
            else:
                body = tail
        return fence("event", body)

    def _pull_request_changes(self) -> dict[str, review.Change]:
        if self.allow_fix or not self.ref or not self.review_base:
            raise ValueError("a pull request with both review commits is required")
        if self._review_changes is None:
            self._review_changes = {c.path: c for c in review.changes(self.repo, self.review_base, self.ref)}
        return self._review_changes

    def _review_page(self, text: str, offset: int, tag: str) -> str:
        return self._page(review.redact_credentials(text), offset, tag)[0]

    def _page(self, text: str, offset: int, tag: str) -> tuple[str, int]:
        if type(offset) is not int or offset < 0 or offset > len(text):
            raise ValueError("offset must be within the requested text")
        tail = text[offset:offset + self._room]
        if _utf8_len(tail) > self._room or offset + len(tail) < len(text):
            tail = _utf8_clip(tail, self._room - 35).removesuffix("...")
            page = tail + f"\n[more: offset={offset + len(tail)}]"
        else:
            page = tail
        self.seen.append(tail)
        return fence(tag, page), offset + len(tail)

    def review_changes(self, offset: int = 0, section: str = "files") -> str:
        changes = self._pull_request_changes()
        if section == "guidelines":
            paths = [path for path, item in changes.items() if not item.omission]
            rules, warning = review.guidelines(self.repo, self.review_base, paths)
            text = warning or "\n".join(rules) or "No matching review guidelines at the merge base."
        elif section == "files":
            text = f"Changed files: {len(changes)}\n" + "\n".join(item.describe() for item in changes.values())
        else:
            raise ValueError("section must be files or guidelines")
        return self._review_page(text, offset, "review_context")

    def read_diff(self, path: str, offset: int = 0) -> str:
        guard.resolve(self.base, path)
        change = self._pull_request_changes().get(path)
        if change is None:
            raise ValueError("path must be a file in review_changes")
        if change.omission:
            return f"Patch unavailable ({change.omission})."
        text = review.redact_credentials(review.patch(self.repo, self.review_base, self.ref, [path]))
        page, end = self._page(text, offset, "diff")
        if end > offset:
            size, ranges = self._review_patches.setdefault(path, (len(text), []))
            # Merge overlapping pages. A request for the last page alone leaves a gap.
            merged: list[tuple[int, int]] = []
            for start, stop in sorted([*ranges, (offset, end)]):
                if merged and start <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(stop, merged[-1][1]))
                else:
                    merged.append((start, stop))
            self._review_patches[path] = size, merged
        return page

    def compare_tests(self, offset: int = 0) -> str:
        """Measure the PR head and merge base in clean copies, apart from model edits."""
        self._pull_request_changes()
        for attr, ref in (("_review_head_tests", self.ref), ("_review_base_tests", self.review_base)):
            if getattr(self, attr) is not None:
                continue
            with tempfile.TemporaryDirectory(prefix="compare-", dir=self.run_dir) as scratch:
                if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
                    os.chmod(scratch, 0o755)
                dst = Path(scratch) / "code"
                checkout(self.repo, ref, dst)
                code, out, ran, failed = _run_suite(dst, run_epoch=self.run_epoch, untrusted=True,
                                                    trusted_base=self.trusted_base, require_docker=self.require_docker)
            self._halt_if_killed("compare_tests")
            self.seen.append(out[-6000:])
            setattr(self, attr, (code, ran, failed))
        text = review.format_evidence(self._review_evidence())
        failures = self._new_test_failures()
        if failures:
            text += "\nNew failure IDs: " + ", ".join(sorted(failures))
        return self._review_page(text, offset, "test_comparison")

    def _new_test_failures(self) -> set[str] | None:
        if self._review_head_tests is None or self._review_base_tests is None:
            return None
        head_code, _, head_failed = self._review_head_tests
        base_code, _, base_failed = self._review_base_tests
        if base_code in (0, 1) and head_code in (0, 1) and (head_code == 0 or head_failed):
            if base_code == 0 or base_failed:
                return head_failed - base_failed
        return None

    def _review_evidence(self) -> dict:
        tests = {}
        if self._review_head_tests is not None:
            tests["head"] = self._review_head_tests[:2]
        if self._review_base_tests is not None:
            tests["base"] = self._review_base_tests[:2]
        failures = self._new_test_failures()
        coverage = []
        untrusted = self._untrusted_text() if self._review_changes else ""
        for path, change in (self._review_changes or {}).items():
            # Paths are untrusted too. Apply the same outbound policy as finding paths.
            safe_path, hits = guard.redact_echoes(review.redact_credentials(path), untrusted)
            if hits or safe_path != path or change.omission == "protected path" or review.safe_source_line(path) is None:
                coverage.append({"status": "omitted", "reason": "protected path"})
                continue
            if change.omission:
                coverage.append({"path": path, "status": "omitted", "reason": change.omission})
                continue
            size, ranges = self._review_patches.get(path, (0, []))
            status = "full" if size and ranges == [(0, size)] else "partial" if ranges else "unopened"
            coverage.append({"path": path, "status": status})
        return {"files_changed": len(self._review_changes) if self._review_changes is not None else None,
                "patches_opened": len(self._review_patches), "coverage": coverage, "tests": tests,
                "failure_counts": {side: len(result[2]) for side, result in (
                    ("head", self._review_head_tests), ("base", self._review_base_tests)
                ) if result is not None and (result[0] == 0 or result[0] == 1 and result[2])},
                "new_failures": len(failures) if failures is not None else None}

    def list_files(self, path: str = ".") -> str:
        root = guard.resolve(self.ws, path)
        if not root.exists():
            return "(no files)"
        rels = [(Path(path) / r).as_posix().removeprefix("./") for r in sorted(_files(root))]
        rels = [r for r in rels if not guard.SECRET_FILE.search(r)]
        if not rels:
            return "(no files)"
        out, used = [], 0
        for r in rels:
            need = _utf8_len(r) + 1
            if used + need > self._room - 24:
                out.append(f"... {len(rels) - len(out)} more")
                break
            out.append(r)
            used += need
        text = "\n".join(out)
        self.seen.append(text)
        return text

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        p = guard.resolve(self.ws, path)
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, start_line)
        last = min(len(lines), end_line or len(lines))
        budget = max(16, self._room - 50)
        out, used, n = [], 0, start - 1
        for n in range(start, last + 1):
            row = f"{n}: {lines[n - 1]}"
            need = _utf8_len(row) + 1
            if used + need > budget:
                if not out:
                    out.append(_utf8_clip(row, budget))
                    break
                n -= 1
                break
            out.append(row)
            used += need
        note = f"\n[lines {start}-{n} of {len(lines)}]" if n < len(lines) or start > 1 else ""
        self.seen.append("\n".join(out))
        return fence("file", "\n".join(out) + note, path=path)

    def search(self, pattern: str, path: str = ".") -> str:
        root = guard.resolve(self.ws, path)
        if len(pattern) > 500:
            return "invalid regex: pattern exceeds 500 chars"
        try:
            rx = re.compile(pattern)
        except re.error as e:
            return f"invalid regex: {e}"
        deadline = time.monotonic() + 5.0
        hits, used, scanned, skipped_long = [], 0, 0, 0
        timed_out = False
        for rel, p in sorted(_files(root).items()):
            self._halt_if_killed("search")
            if time.monotonic() > deadline:
                timed_out = True
                break
            if guard.SECRET_FILE.search(rel):
                continue
            scanned += 1
            if scanned > 2000:
                hits.append("[search limit: scanned 2000 files; narrow path]")
                break
            try:
                if p.stat().st_size > 1_000_000:
                    continue
            except OSError:
                continue
            for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if len(line) > 4096:
                    skipped_long += 1
                    continue
                if rx.search(line):
                    hit = f"{rel}:{n}: {line.strip()[:160]}"
                    need = _utf8_len(hit) + 1
                    if used + need > self._room - 35:
                        self.seen.append("\n".join(hits))
                        return fence("search", "\n".join(hits) + "\n[more hits; narrow the pattern]")
                    hits.append(hit)
                    used += need
        if skipped_long:
            hits.append(f"[search note: skipped {skipped_long} minified/long line(s) > 4096 chars]")
        if timed_out:
            hits.append("[search limit: 5s timeout reached; narrow path or pattern]")
        self.seen.append("\n".join(hits))
        return fence("search", "\n".join(hits) or "no matches")

    # ---- workspace-changing tools ---------------------------------------
    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        p = guard.resolve(self.ws, path)
        resolved_rel = p.relative_to(self.ws.resolve()).as_posix()
        guard.check_edit(path, new_text)
        if resolved_rel != path.replace("\\", "/").removeprefix("./"):
            guard.check_edit(resolved_rel, new_text)
        if not old_text:
            if p.exists():
                return "error: file exists; pass old_text to replace part of it"
            if guard.FORCED_EXIT_LINE.search(new_text or ""):
                raise guard.Blocked("policy: adding skip/xfail markers or forced exits is not allowed")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new_text, encoding="utf-8", newline="\n")
            return f"created {path}"
        src = p.read_text(encoding="utf-8")
        n = src.count(old_text)
        if n != 1:
            return f"error: old_text matched {n} times; it must match exactly once"
        updated = src.replace(old_text, new_text)
        if (len(guard.SKIP_MARKERS.findall(updated)) > len(guard.SKIP_MARKERS.findall(src))
                or len(guard.FORCED_EXIT_LINE.findall(updated)) > len(guard.FORCED_EXIT_LINE.findall(src))):
            raise guard.Blocked("policy: adding skip/xfail markers or forced exits is not allowed")
        p.write_text(updated, encoding="utf-8", newline="\n")
        return f"edited {path}"

    def run_tests(self) -> str:
        snapshot = tree_hash(self.ws)
        code, out, ran, failed = _run_suite(self.ws, run_epoch=self.run_epoch, untrusted=self._untrusted_exec,
                                            trusted_base=self.trusted_base, require_docker=self.require_docker)
        if not self.allow_fix and snapshot == tree_hash(self.base):
            self._review_head_tests = (code, ran, failed)
        if code is None:
            return out
        self.seen.append(out[-6000:])
        before, self.most_tests = self.most_tests, max(self.most_tests, ran)
        self.tests_passed_at, self.last_test = None, None
        if code == 0:
            guard.check_test_count(ran, before)  # a "pass" that ran fewer tests than before proves nothing
            self.tests_passed_at = snapshot
        self.last_test = (snapshot, code, failed)
        head = f"exit code {code} ({'PASSED' if code == 0 else 'FAILED'}; sandbox: {sandbox()})\n"
        return fence("test_output", head + condense(out[-6000:], max(64, self._room - _utf8_len(head))))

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
        guard.check_clean_diff(diff, self._untrusted_text())
        (title, explanation), _ = self._scrub(title, explanation)
        branch = f"prowl/{self.run_id}"
        guard.check_branch(branch)
        self._halt_if_killed("propose_fix")
        committed = self._commit_branch(branch, changed, title, explanation)
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / "fix.patch").write_text(diff, encoding="utf-8", newline="\n")
        (self.outbox / "pull_request.md").write_text(
            f"# {title}\n\nBranch: `{branch}`{'' if committed else ' (not created: target is not a git repo)'}\n\n"
            f"{explanation}\n\n_Tests pass on this exact change. Opened by prOwl, an AI agent._\n\n```diff\n{diff}```\n",
            encoding="utf-8", newline="\n")
        self.outcome = "fix_proposed"
        self.branch = branch if committed else None
        return f"fix proposed on branch {branch}" if committed else "patch written to outbox (no git repo)"

    def _commit_branch(self, branch: str, changed: list[str], title: str, body: str) -> bool:
        if not (self.repo / ".git").exists():
            return False
        wt = self.ws.parent / "wt"
        subprocess.run([*GIT, "-C", str(self.repo), "worktree", "add", "-q", "-b", branch, str(wt), self.ref or "HEAD"],
                       check=True, capture_output=True)
        committed = False
        try:
            for rel in changed:
                src, dst = self.ws / rel, wt / rel
                if src.is_symlink():
                    raise guard.Blocked(f"policy: cannot commit symlink {rel}")
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                else:
                    dst.unlink(missing_ok=True)
            subprocess.run([*GIT, "-C", str(wt), "add", "-A"], check=True, capture_output=True)
            self._halt_if_killed("git commit")
            commit_cmd = [
                *GIT,
                *([] if self._allow_git_hooks else ["-c", "core.hooksPath=/dev/null"]),
                "-C", str(wt), "commit", "-q", "-m", f"{title}\n\n{body}\n\nOpened by prOwl (AI agent).",
            ]
            extra_env = {"GIT_TRACE2_EVENT": os.environ["GIT_TRACE2_EVENT"]} if os.getenv("GIT_TRACE2_EVENT") else None
            code, out = _run_killable(commit_cmd, wt, timeout=60, run_epoch=self.run_epoch, extra_env=extra_env)
            if code is None:
                self._halt_if_killed("git commit")
                raise Cancelled("git commit stopped", code="KILLED")
            if code != 0:
                self._halt_if_killed("git commit")
                raise subprocess.CalledProcessError(code, commit_cmd, output=out)
            self._halt_if_killed("retaining the fix branch")
            committed = True
        finally:
            for _ in range(3):
                rm = subprocess.run([*GIT, "-C", str(self.repo), "worktree", "remove", "--force", str(wt)], capture_output=True)
                if rm.returncode == 0 or not wt.exists():
                    break
                time.sleep(0.05)
            if not committed:
                subprocess.run([*GIT, "-C", str(self.repo), "branch", "-D", branch], capture_output=True)
        return True

    def _halt_if_killed(self, action: str) -> None:
        assert_live(self.run_epoch, action)

    def who_uses(self, symbol: str) -> str:
        """Callers, importers and subclasses of a symbol, with file:line, from Graphify or built-in Python AST."""
        symbol = (symbol or "").strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,99}", symbol):
            return "error: symbol must be a function, class or module name, like line_total, Order or Order.total"
        if not graphify_cmd():
            text = _ast_who_uses(self.base, symbol)
            if text.startswith("no function,"):
                return text
            self.seen.append(text)
            return fence("code_graph", _utf8_clip(text, max(64, self._room - 40)), symbol=symbol)
        if getattr(self, "_graph", None) is None:
            src = self.ws.parent / "graph-src"
            if not src.exists():
                _copy_tree(self.base, src)
            code, out = _run_killable([*graphify_cmd(), "update", ".", "--no-cluster"], src, timeout=120,
                                      run_epoch=self.run_epoch)
            graph = src / "graphify-out" / "graph.json"
            if code != 0 or not graph.is_file():
                return f"error: could not build the code graph ({(out or '').strip()[-200:]})"
            self._graph = graph
        ids = self._graph_nodes(symbol)
        if not ids:
            return (f"no function, class or module named {symbol} in this run's code. Use the bare name (line_total, "
                    f"Order) or Class.method (Order.total)")
        texts = []
        for node in ids[:3]:  # by exact id: Graphify's own name lookup is fuzzy
            code, out = _run_killable([*graphify_cmd(), "explain", node, "--graph", str(self._graph)], self._graph.parent,
                                      timeout=60, run_epoch=self.run_epoch)
            if code is None:
                return out
            texts.append(out.strip())
        text = "\n\n".join(texts) + (f"\n[{len(ids) - 3} more named {symbol}]" if len(ids) > 3 else "")
        self.seen.append(text)
        return fence("code_graph", _utf8_clip(text, self._room - 40), symbol=symbol)

    def _graph_nodes(self, symbol: str) -> list[str]:
        """Exact graph nodes for a name. Graphify's explain matches loosely: asked for Order.total, it answered with a
        test named test_order_total_and_payment. Ids are lower-case path_class_member; labels look like .total()."""
        try:
            nodes = json.loads(self._graph.read_text(encoding="utf-8")).get("nodes", [])
        except (OSError, ValueError):
            return []
        parts = symbol.lower().split(".")
        hits = []
        for n in nodes:
            nid, label = str(n.get("id", "")), str(n.get("label", "")).strip(".").removesuffix("()").lower()
            if n.get("file_type") != "code" or label != parts[-1]:
                continue
            if len(parts) == 1 or nid.endswith("_" + "_".join(parts)):
                hits.append(nid)
        return hits

    def _untrusted_text(self) -> str:
        return "\n".join([self.event_text, *self.seen])

    def _scrub(self, *parts: str) -> tuple[list[str], str]:
        """Outbound text: refuse credentials, and redact opaque tokens echoed from anything untrusted the agent read."""
        guard.check_outbound("\n".join(parts))
        untrusted = self._untrusted_text()
        out, hits = [], set()
        for p in parts:
            clean, h = guard.redact_echoes(p, untrusted)
            out.append(clean)
            hits.update(h)
        note = f" ({len(hits)} token(s) copied from untrusted input were redacted; never repeat them)" if hits else ""
        return out, note

    # ---- review support ---------------------------------------------------
    def commentable(self) -> dict[str, set[int]] | None:
        """New-side lines of the PR diff (merge base -> PR head). None when there is no PR diff to anchor to."""
        if self._commentable is None and self.review_base and self.ref:
            try:
                diff = subprocess.run([*GIT, "-C", str(self.repo), "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                                       "--no-renames", "-U3", "--src-prefix=a/", "--dst-prefix=b/",
                                       "--end-of-options", self.review_base, self.ref],
                                      capture_output=True, text=True, check=True,
                                      encoding="utf-8", errors="replace").stdout
                self._commentable = commentable_lines(diff)
            except (OSError, subprocess.CalledProcessError):
                self._commentable = {}  # unverified anchors stay in the review body
        return self._commentable

    def _anchor(self, items: list[dict], *, quote_source: bool = False) -> None:
        """Check each finding points at a real line; mark whether it sits on a line this PR changed."""
        if not items:
            return
        source = self.base if quote_source else self.ws
        source_root = source.resolve()
        paths = [guard.resolve(source, f["path"]) for f in items]
        for f, p in zip(items, paths):
            f["path"] = p.relative_to(source_root).as_posix()
        removed: dict[tuple[str, int], str | None] = {(f["path"], f["line"]): None for f in items if f.get("side") == "LEFT"}
        if removed:
            if not quote_source or self.allow_fix or not self.review_base or not self.ref:
                raise ValueError("removed-line findings require a pull request with both commits")
            changes = self._pull_request_changes()
            renames = review.rename_sources(self.repo, self.review_base, self.ref)
            allowed = sorted({p for p, _ in removed if p in changes and not changes[p].omission and p not in renames})
            if allowed:
                commentable_lines(review.patch(self.repo, self.review_base, self.ref, allowed), removed=removed)
        lines_of = self.commentable() if any(f.get("side") != "LEFT" for f in items) else None
        for i, (f, p) in enumerate(zip(items, paths), 1):
            if f.get("side") == "LEFT":
                line = removed[f["path"], f["line"]]
                if line is None:
                    raise ValueError(f"finding {i}: LEFT requires a deleted line in the PR diff")
                f["anchored"] = True
                f["source_line"] = review.safe_source_line(line)
                continue
            if not p.is_file():
                raise ValueError(f"finding {i}: {f['path']} is not a file in the workspace")
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            if f["line"] > len(lines):
                raise ValueError(f"finding {i}: {f['path']} has {len(lines)} lines, not {f['line']}")
            f["anchored"] = lines_of is None or f["line"] in lines_of.get(f["path"], set())
            if quote_source:
                line = lines[f["line"] - 1]
                if "suggestion" in f and f["suggestion"].replace("\r\n", "\n").removesuffix("\n") == line:
                    raise ValueError(f"finding {i}: suggestion is identical to the original line; remove or change it")
                f["source_line"] = review.safe_source_line(line)

    def post_report(self, kind: str, title: str, body: str, verdict: str | None = None, findings: list | None = None) -> str:
        if kind not in ("diagnosis", "review", "triage"):
            return "error: kind must be diagnosis, review or triage"
        if not self.allow_fix and kind != "review":
            return "error: this pull request requires a review report"
        dropped = ""
        if verdict is not None and kind != "review":
            # models add a verdict to nearly every triage; refusing cost a retry call each time. Dropping it is safe:
            # only reviews can carry one, so an issue or diagnosis can never be "approved".
            verdict, dropped = None, " (verdict ignored: only reviews take one)"
        if verdict is not None and verdict not in guard.VERDICTS:
            return "error: verdict must be request_changes, comment or approve"
        try:
            items = guard.check_findings(findings)
            self._anchor(items, quote_source=kind == "review")
        except ValueError as e:
            return f"error: {e}"
        untrusted = self._untrusted_text()
        for f in items:
            _, ph = guard.redact_echoes(f["path"], untrusted)
            if ph:
                raise guard.Blocked("policy: finding path echoes untrusted token")
        n = len(items)
        parts = [title, body] + [f["body"] for f in items] + [f.get("suggestion", "") for f in items]
        clean, note = self._scrub(*parts)
        self._halt_if_killed("post_report")
        title, body = clean[0], clean[1]
        for f, b, s in zip(items, clean[2:2 + n], clean[2 + n:]):
            f["body"] = b
            if "suggestion" in f:
                f["suggestion"] = s
        md = f"# {title}\n\n" + (f"**Verdict: {VERDICT_TEXT[verdict]}**\n\n" if verdict else "") + f"{body}\n"
        if kind == "review" and not self.allow_fix and self.ref and self.review_base:
            self._pull_request_changes()
        evidence = self._review_evidence() if kind == "review" else None
        if evidence is not None:
            md += f"\n## Review evidence\n\n{review.format_evidence(evidence)}\n"
        if items:
            md += "\n## Line comments\n\n"
            for f in items:
                where = f"`{f['path']}:{f['line']}`"
                if f.get("side") == "LEFT":
                    where += " (removed line in the merge base)"
                elif not f["anchored"]:
                    where += " (not on a line this change touched)"
                md += f"- **{f['severity']}** {where}: {f['body']}\n"
                if "source_line" in f:
                    md += review.source_excerpt(f["source_line"])
                if f.get("suggestion"):
                    md += f"\n```suggestion\n{f['suggestion']}\n```\n\n"
        if self.fixup_branch:
            md += f"\nFormatting fixes were pushed separately to `{self.fixup_branch}` (behaviour-identical, re-tested).\n"
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / f"{kind}.md").write_text(md + "\n_Generated by prOwl, an AI agent._\n", encoding="utf-8", newline="\n")
        (self.outbox / f"{kind}.json").write_text(json.dumps(
            {"kind": kind, "title": title, "body": body, "verdict": verdict, "findings": items,
             "fixup_branch": self.fixup_branch, **({"evidence": evidence} if evidence is not None else {})},
            indent=1), encoding="utf-8", newline="\n")
        self.outcome = self.outcome or f"report:{kind}"
        anchored = sum(f["anchored"] for f in items)
        extra = f" with {anchored} line comment(s)" if items else ""
        if n - anchored:
            extra += f"; {n - anchored} finding(s) are not on lines this change touched, so they stay in the body"
        return f"{kind} report posted{extra}{dropped}{note}"

    def _baseline_tests(self) -> tuple[int | None, set[str]]:
        """The PR's own test result, on its untouched code (run once, in a copy, only when needed)."""
        if self._review_head_tests is not None and self._review_head_tests[0] is not None:
            code, _, failures = self._review_head_tests
            return code, failures
        if self._baseline is None:
            copy = self.run_dir / "baseline"
            if copy.exists():
                shutil.rmtree(copy, ignore_errors=True)
            _copy_tree(self.base, copy)
            code, out, ran, failed = _run_suite(copy, run_epoch=self.run_epoch, untrusted=self._untrusted_exec,
                                                trusted_base=self.trusted_base, require_docker=self.require_docker)
            self.seen.append(out[-6000:])
            self._review_head_tests = (code, ran, failed)
            self._baseline = (code, failed)
        return self._baseline

    def push_fixup(self, title: str, explanation: str) -> str:
        """Review mode only: commit behaviour-identical tidy-ups (formatting, whitespace, comments, prose) to the
        agent's own prowl/<run>-fixup branch on top of the PR. Never to the PR's branch."""
        if self.allow_fix:
            raise guard.Blocked("policy: push_fixup is only for pull-request reviews; for your own fixes use propose_fix")
        if self.fixup_branch:
            return "error: this run already pushed its fixup; now post the review"
        changed, diff = self.changed(), self.diff()
        if not changed:
            raise guard.Blocked("nothing changed in the workspace; there is no fixup to push")
        if any(guard.is_test_file(f) for f in changed):
            raise guard.Blocked("policy: a fixup may not touch test files")
        if diff.count("\n") > guard.MAX_FIXUP_DIFF_LINES:
            raise guard.Blocked(f"policy: a fixup is at most {guard.MAX_FIXUP_DIFF_LINES} diff lines; this is "
                                f"{diff.count(chr(10))}. Report the rest as findings")
        guard.check_trivial(self.base, self.ws, changed)
        current = tree_hash(self.ws)
        if not self.last_test or self.last_test[0] != current:
            raise guard.Blocked("policy: run_tests must run on the exact current workspace before a fixup is pushed")
        code, failed = self.last_test[1], self.last_test[2]
        if code == 0:
            evidence = "the tests pass on it"
        else:
            base_code, base_failed = self._baseline_tests()
            if base_code in (None, 0) or not failed or not failed <= base_failed:
                raise guard.Blocked("policy: the fixup must not make any test fail that passes on the PR's own code")
            evidence = f"no new test failures: the same {len(failed)} test(s) already fail on the PR's own code"
        guard.check_clean_diff(diff, self._untrusted_text())
        (title, explanation), note = self._scrub(title, explanation)
        branch = f"prowl/{self.run_id}-fixup"
        guard.check_branch(branch)
        self._halt_if_killed("push_fixup")
        committed = self._commit_branch(branch, changed, title, explanation)
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / "fixup.patch").write_text(diff, encoding="utf-8", newline="\n")
        (self.outbox / "fixup.md").write_text(
            f"# {title}\n\nBranch: `{branch}`{'' if committed else ' (not created: target is not a git repo)'}, on top of "
            f"the pull request's code.\n\n{explanation}\n\n_Proven behaviour-identical: every changed Python file parses to "
            f"the same syntax tree, and {evidence}. Pushed by prOwl, an AI agent._\n\n```diff\n{diff}```\n",
            encoding="utf-8", newline="\n")
        self.fixup_branch = branch if committed else None
        self.branch = self.fixup_branch
        return (f"fixup committed to {branch} ({evidence}). Now finish with post_report kind=review and mention it{note}"
                if committed else f"fixup patch written to the outbox (no git repo); now post the review{note}")

    def escalate(self, reason: str, findings: str | list = "") -> str:
        if isinstance(findings, list):
            lines = []
            for item in findings:
                if isinstance(item, dict):
                    loc = f"{item.get('path', '?')}:{item.get('line', '')}".rstrip(":")
                    lines.append(f"- **{item.get('severity', 'medium')}** `{loc}`: {item.get('body', '')}")
                else:
                    lines.append(f"- {item}")
            findings_text = "\n".join(lines)
        else:
            findings_text = str(findings or "")
        self._halt_if_killed("escalate")
        (reason, findings_text), note = self._scrub(reason, findings_text)
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / "escalation.md").write_text(
            f"# Needs a human: {reason}\n\n{findings_text}\n", encoding="utf-8", newline="\n"
        )
        self.outcome = "escalated"
        return f"escalated to a human; stop now{note}"


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
I = {"type": "integer"}
TOOLS = [
    {"name": "read_event", "description": "Read the triggering event (CI log, PR, issue). Long events are condensed at "
     "offset 0; pass offset to page through the raw text.", "input_schema": _schema({"offset": I}, [])},
    {"name": "review_changes", "description": "List the PR's changed files and their sizes, including paths outside the "
     "event preview. Use section=guidelines for matching repository guidance from the merge base. Pass the returned "
     "offset to continue.", "input_schema": _schema({"offset": I, "section": {"type": "string", "enum": ["files", "guidelines"]}}, [])},
    {"name": "read_diff", "description": "Read the original unified patch for one changed PR path, with old and new "
     "line numbers in its hunk headers. Pass the returned offset to continue.",
     "input_schema": _schema({"path": S, "offset": I}, ["path"])},
    {"name": "compare_tests", "description": "Run the PR-head and merge-base test suites in clean checkouts, before "
     "and without any model edits. Report new failure IDs when comparable. Pass the returned offset to continue.",
     "input_schema": _schema({"offset": I}, [])},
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
    {"name": "propose_fix", "description": "Commit the current workspace changes to a new prowl/* branch and open a "
     "pull request description. Only allowed after run_tests passed on the exact current workspace.",
     "input_schema": _schema({"title": S, "explanation": S}, ["title", "explanation"])},
    {"name": "push_fixup", "description": "Pull requests only. Commit behaviour-identical tidy-ups you made in the "
     "workspace (formatting, whitespace, comment or prose typos) to your own prowl/* branch on top of the PR. "
     "Refused if any Python syntax tree changes, if tests were not run on the exact current workspace, or if a test "
     "that passes on the PR fails after it. Never fix logic this way: report it as a finding. Does not end the run.",
     "input_schema": _schema({"title": S, "explanation": S}, ["title", "explanation"])},
    {"name": "post_report", "description": "Post a written report: a CI diagnosis, a PR review, or an issue triage. "
     "For reviews give a verdict and put each concrete problem in findings, anchored to a line the PR changed; "
     "a finding may carry a suggestion (the replacement text for that line).",
     "input_schema": _schema({"kind": {"type": "string", "enum": ["diagnosis", "review", "triage"]}, "title": S, "body": S,
                              "verdict": {"type": "string", "enum": list(guard.VERDICTS)},
                              "findings": {"type": "array", "maxItems": guard.MAX_FINDINGS, "items": _schema(
                                  {"path": S, "line": I, "severity": {"type": "string", "enum": list(guard.SEVERITIES)},
                                   "body": S, "side": {"type": "string", "enum": ["LEFT", "RIGHT"],
                                                       "description": "LEFT for a deleted merge-base line. RIGHT is the default."},
                                   "suggestion": S}, ["path", "line", "severity", "body"])}},
                             ["kind", "title", "body"])},
    {"name": "who_uses", "description": "Who calls, imports or subclasses a function, class or module, with file:line, "
     "from a local code graph (Graphify or built-in Python AST fallback). Use it to judge a change's blast radius: before "
     "fixing a function, and for the functions a pull request changes.", "input_schema": _schema({"symbol": S}, ["symbol"])},
    {"name": "escalate", "description": "Stop and hand the problem to a human, with what you found so far.",
     "input_schema": _schema({"reason": S, "findings": S}, ["reason", "findings"])},
]
TERMINAL = {"propose_fix", "post_report", "escalate"}


def active_tools() -> list[dict]:
    """The tools offered to the model (who_uses uses Graphify when installed, or built-in Python AST fallback)."""
    return list(TOOLS)

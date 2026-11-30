"""Audit trail and kill switch. One JSONL file per run; every decision lands here.

The trail is hash-chained: each record carries `prev`, the SHA-256 of the line before it (the first record
chains to a hash of the run id). Editing, deleting or reordering any line breaks the chain, and
`python -m prowl audit` finds the first line that no longer fits."""
import contextlib
import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import time
import uuid
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

ROOT = Path(__file__).resolve().parent.parent  # code, examples, demo repos
HOME = Path(os.getenv("PROWL_HOME", ROOT))  # runtime state: runs/, outbox/, inbox/ (tests point this elsewhere)
RUNS = HOME / "runs"
STOP_FILE = RUNS / "STOP"
KILL_STATE = RUNS / "kill_state.json"
KILL_LOCK = RUNS / "kill_state.lock"
_WRITE = threading.RLock()


class Cancelled(Exception):
    """The kill switch paused the run or invalidated its epoch."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


def _kill_paths() -> tuple[Path, Path, Path]:
    base = STOP_FILE.parent
    state = KILL_STATE if KILL_STATE.parent == base else base / "kill_state.json"
    lock = KILL_LOCK if KILL_LOCK.parent == base else base / "kill_state.lock"
    return STOP_FILE, state, lock


@contextlib.contextmanager
def _file_lock(lock_path: Path, *, local_lock=_WRITE):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with local_lock:
        with lock_path.open("a+b") as f:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    try:
        # Windows refuses to replace a file another process has open (a reader, a virus scan): back off for up to ~1 s
        for i in range(10):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == 9:
                    raise
                time.sleep(min(0.002 * 2 ** i, 0.25))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _read_kill_state(state_path: Path) -> dict:
    for i in range(10):
        try:
            text = state_path.read_text(encoding="utf-8")
            data = json.loads(text)
            if not isinstance(data, dict) or type(data.get("epoch")) is not int or data["epoch"] < 0 or not isinstance(data.get("killed"), bool):
                raise Cancelled("kill state unreadable", code="KILL_STATE_ERROR")
            return data
        except FileNotFoundError:
            return {"epoch": 0, "killed": False}
        except PermissionError:
            if i == 9:
                raise Cancelled("kill state unreadable", code="KILL_STATE_ERROR") from None
            time.sleep(min(0.002 * 2 ** i, 0.25))
        except (OSError, ValueError) as e:
            raise Cancelled("kill state unreadable", code="KILL_STATE_ERROR") from e
    raise Cancelled("kill state unreadable", code="KILL_STATE_ERROR")


def epoch() -> int:
    _, state_path, _ = _kill_paths()
    return int(_read_kill_state(state_path)["epoch"])


# $ per million tokens: input, output, cache write (5m), cache read
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-opus-5": (4.00, 20.00, 5.00, 0.20),
    "claude-fable-5-2": (3.00, 15.00, 3.75, 0.15),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
    "claude-opus-4": (15.00, 75.00, 18.75, 1.50),
    "claude-sonnet-4": (3.00, 15.00, 3.75, 0.30),
    "claude-haiku-4": (0.80, 4.00, 1.00, 0.08),
    "claude-3-5-sonnet": (3.00, 15.00, 3.75, 0.30),
    "claude-3-5-haiku": (0.80, 4.00, 1.00, 0.08),
    "gpt-5": (2.00, 10.00, 0.0, 0.50),
    "gpt-4.1-mini": (0.40, 1.60, 0.0, 0.10),
    "gpt-4.1": (2.00, 8.00, 0.0, 0.50),
    "gpt-4o-mini": (0.15, 0.60, 0.0, 0.075),
    "gpt-4o": (2.50, 10.00, 0.0, 1.25),
    "o3-mini": (1.10, 4.40, 0.0, 0.55),
    "o3": (2.00, 8.00, 0.0, 0.50),
    "gemini-2.5-flash": (0.15, 0.60, 0.0, 0.0375),
    "gemini-2.5-pro": (1.25, 10.00, 0.0, 0.3125),
    "gemini-2.0-flash": (0.10, 0.40, 0.0, 0.025),
}
_PRICES_BY_LEN = sorted(PRICES.items(), key=lambda kv: len(kv[0]), reverse=True)


def killed() -> bool:
    return STOP_FILE.exists()


def is_live(run_epoch: int | None = None) -> bool:
    if killed():
        return False
    try:
        _, state_path, _ = _kill_paths()
        cur = _read_kill_state(state_path)
    except Cancelled:
        return False
    if cur.get("killed"):
        return False
    if run_epoch is not None and int(cur["epoch"]) != run_epoch:
        return False
    return True


def assert_live(run_epoch: int | None = None, action: str = "operation") -> None:
    if killed():
        raise Cancelled(f"kill switch engaged; {action} blocked", code="KILLED")
    _, state_path, _ = _kill_paths()
    cur = _read_kill_state(state_path)
    if cur.get("killed"):
        raise Cancelled(f"kill switch engaged; {action} blocked", code="KILLED")
    if run_epoch is not None:
        actual = int(cur["epoch"])
        if actual != run_epoch:
            raise Cancelled(f"kill epoch changed ({run_epoch} -> {actual}); {action} blocked", code="STALE_EPOCH")


def kill(reason: str = "manual") -> int:
    stop_path, state_path, lock_path = _kill_paths()
    with _file_lock(lock_path):
        _atomic_write(stop_path, f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {reason}\n")
        cur = _read_kill_state(state_path)
        new_epoch = int(cur["epoch"]) + 1
        _atomic_write(state_path, json.dumps({"epoch": new_epoch, "killed": True, "reason": reason, "t": time.time()}))
        return new_epoch


def clear_kill() -> int:
    new_epoch, _ = resume_kill_state()
    return new_epoch


def resume_kill_state() -> tuple[int, bool]:
    """Resume under the kill lock and report whether an explicit Stop was pending."""
    stop_path, state_path, lock_path = _kill_paths()
    with _file_lock(lock_path):
        cur = _read_kill_state(state_path)
        was_stopped = stop_path.exists() or bool(cur["killed"])
        new_epoch = int(cur["epoch"]) + 1
        _atomic_write(state_path, json.dumps({"epoch": new_epoch, "killed": False, "t": time.time()}))
        stop_path.unlink(missing_ok=True)
        return new_epoch, was_stopped


def stop_reason() -> str | None:
    _, state_path, _ = _kill_paths()
    try:
        cur = _read_kill_state(state_path)
        if cur.get("killed") and cur.get("reason"):
            return str(cur["reason"])
    except Cancelled:
        pass
    try:
        return STOP_FILE.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def stop_age_ms() -> int | None:
    """Milliseconds since the kill switch was engaged: logged when a run stops, so the stop time is measured."""
    _, state_path, _ = _kill_paths()
    try:
        cur = _read_kill_state(state_path)
        if cur.get("killed") and type(cur.get("t")) in (int, float) and math.isfinite(cur["t"]):
            return max(0, round((time.time() - cur["t"]) * 1000))
    except Cancelled:
        pass
    try:
        return max(0, round((time.time() - STOP_FILE.stat().st_mtime) * 1000))
    except OSError:
        return None


def _tok(usage, *names: str) -> int:
    for name in names:
        val = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        if val is not None:
            return int(val)
    return 0


def cost_of(model: str, usage, free: bool = False) -> float:
    if free:
        return 0.0
    # dated ids (claude-opus-5-5-2026...) match by longest prefix; unknown models bill at the highest rate
    p_in, p_out, p_cw, p_cr = next((p for m, p in _PRICES_BY_LEN if (model or "").startswith(m)), max(PRICES.values()))
    in_tok = _tok(usage, "input_tokens", "prompt_tokens")
    out_tok = _tok(usage, "output_tokens", "completion_tokens")
    cw_tok = _tok(usage, "cache_creation_input_tokens")
    details = usage.get("prompt_tokens_details") if isinstance(usage, dict) else getattr(usage, "prompt_tokens_details", None)
    cr_tok = _tok(usage, "cache_read_input_tokens", "cached_tokens") or (_tok(details, "cached_tokens") if details else 0)
    return (in_tok * p_in + out_tok * p_out + cw_tok * p_cw + cr_tok * p_cr) / 1_000_000


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


GENESIS_PREFIX = "prowl-trace:"
LEGACY_PREFIXES = ("nightshift-trace:",)  # trails written before the project was renamed from Nightshift


def genesis(run_id: str, prefix: str = GENESIS_PREFIX) -> str:
    return _sha(f"{prefix}{run_id}")


def _last_line(path: Path) -> str | None:
    """The last complete line of a file, read from the end so long traces stay cheap."""
    if not path.exists():
        return None
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        chunk = 4096
        while True:
            start = max(0, size - chunk)
            f.seek(start)
            data = f.read(size - start)
            lines = [l.rstrip(b"\r") for l in data.split(b"\n") if l.strip()]
            if len(lines) >= 2 or start == 0:
                return lines[-1].decode("utf-8") if lines else None
            chunk *= 4


def _trace_key_path() -> Path:
    if os.getenv("PROWL_TRACE_KEY"):
        return Path(os.environ["PROWL_TRACE_KEY"])
    if HOME.resolve() != ROOT.resolve():
        return HOME / ".trace.key"
    return Path.home() / ".config" / "prowl" / "trace.key"


def _parse_trace_key(kp: Path) -> bytes | None:
    try:
        raw = kp.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return bytes.fromhex(raw)
    except ValueError:
        return raw.encode("utf-8")


def _read_existing_trace_key() -> bytes | None:
    return _parse_trace_key(_trace_key_path())


def _trace_key() -> bytes:
    kp = _trace_key_path()
    with _file_lock(kp.with_suffix(".lock")):
        existing = _parse_trace_key(kp)
        if existing is not None:
            return existing
        kp.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(kp.parent, 0o700)
            except OSError:
                pass
        secret = secrets.token_hex(32)
        _atomic_write(kp, secret + "\n")
        if os.name != "nt":
            os.chmod(kp, 0o600)
        return bytes.fromhex(secret)


def _sanitize_json(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    return obj


def _record_sig(rec: dict, key: bytes) -> str:
    unsigned = _sanitize_json({k: v for k, v in rec.items() if k != "sig"})
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str, allow_nan=False)
    return hmac.new(key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _rotate_legacy_unsigned(path: Path, run_id: str) -> str | None:
    """Archive an intact pre-HMAC unsigned trace before appending HMAC-signed records."""
    last = _last_line(path)
    if not last:
        return None
    try:
        last_rec = json.loads(last)
    except ValueError:
        return last
    if isinstance(last_rec, dict) and not last_rec.get("sig"):
        r = verify_chain(path, run_id)
        if r["status"] == "intact" and not r["signed"]:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            dst = path.with_name(f"trace.legacy-{stamp}.jsonl")
            n = 1
            while dst.exists():
                dst = path.with_name(f"trace.legacy-{stamp}-{n}.jsonl")
                n += 1
            os.replace(path, dst)
            return None
    return last


class Trace:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.dir = RUNS / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "trace.jsonl"
        self.cost = 0.0
        self.step = 0

    def log(self, kind: str, **data) -> None:
        key = _trace_key()
        with _file_lock(self.path.with_suffix(".lock")):  # serializes chain head updates across threads/processes
            last = _rotate_legacy_unsigned(self.path, self.run_id)
            raw_rec = _sanitize_json({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "run": self.run_id, "step": self.step,
                                      "kind": kind, "cost_usd": round(self.cost, 4), **data,
                                      "prev": _sha(last) if last else genesis(self.run_id)})
            rec = json.loads(json.dumps(raw_rec, default=str, allow_nan=False))
            rec["sig"] = _record_sig(rec, key)
            with self.path.open("a", encoding="utf-8", newline="\n") as f:  # same bytes on every OS: the chain hashes lines
                f.write(json.dumps(rec, default=str, allow_nan=False) + "\n")
        _echo(rec)


def verify_chain(path: Path, run_id: str | None = None, strict: bool = False) -> dict:
    """Recompute the hash chain (and HMAC signatures when present).
    Returns {"ok", "records", "status", "bad_line", "signed"}.
    status: "intact", "broken" (a line was edited, removed, reordered, or forged), "unchained", or "empty"."""
    # a trace outside this machine's runs/ (committed evidence, a copy) may be signed with another machine's key
    foreign = RUNS.resolve() not in path.resolve().parents
    return verify_trace(path.read_text(encoding="utf-8"), run_id, strict, foreign_ok=foreign)


def verify_trace(text: str, run_id: str | None = None, strict: bool = False, foreign_ok: bool = False, *,
                 chain_only: bool = False) -> dict:
    """Verify an in-memory snapshot so callers can use the exact records they checked."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return {"ok": False, "records": 0, "status": "empty", "bad_line": None, "signed": False}
    try:
        first_obj = json.loads(lines[0])
    except ValueError:
        return {"ok": False, "records": len(lines), "status": "broken", "bad_line": 1, "signed": False}
    if not isinstance(first_obj, dict):
        return {"ok": False, "records": len(lines), "status": "broken", "bad_line": 1, "signed": False}
    run_id = run_id or first_obj.get("run")
    expected = genesis(run_id)
    parsed: list[dict] = []
    saw_signed: bool | None = None
    for n, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n, "signed": False}
        if not isinstance(rec, dict) or "prev" not in rec:
            if n == 1:
                return {"ok": False, "records": len(lines), "status": "unchained", "bad_line": None, "signed": False}
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n, "signed": False}
        if rec["prev"] != expected and not (n == 1 and rec["prev"] in {genesis(run_id, p) for p in LEGACY_PREFIXES}):
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n, "signed": False}
        has_sig = isinstance(rec.get("sig"), str) and bool(rec.get("sig"))
        if saw_signed is None:
            saw_signed = has_sig
        elif has_sig != saw_signed:
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n, "signed": False}
        parsed.append(rec)
        expected = _sha(line)
    signed = bool(saw_signed)
    if signed:
        key = None if chain_only else _read_existing_trace_key()
        if key is None:  # signed on another machine (e.g. committed evidence): the chain checks out, signatures can't be checked here
            return {"ok": False, "records": len(lines), "status": "unverified", "bad_line": None, "head": expected, "signed": False}
        bad = [n for n, rec in enumerate(parsed, 1)
               if not hmac.compare_digest(rec["sig"].encode("utf-8"), _record_sig(rec, key).encode("ascii"))]
        if bad and foreign_ok and len(bad) == len(parsed):  # every line signed with a key this machine doesn't hold
            return {"ok": False, "records": len(lines), "status": "unverified", "bad_line": None, "head": expected, "signed": False}
        if bad:
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": bad[0], "signed": False}
    ok = signed if strict else True
    return {"ok": ok, "records": len(lines), "status": "intact", "bad_line": None, "head": expected, "signed": signed}


COLORS = {"guard_block": "31", "killed": "31;1", "budget_stop": "33", "run_end": "32;1", "tool_call": "36", "model": "35"}


def _echo(rec: dict) -> None:
    kind = rec["kind"]
    detail = {k: v for k, v in rec.items() if k not in ("t", "run", "step", "kind", "cost_usd", "prev", "sig")}
    text = json.dumps(detail, default=str)
    if len(text) > 220:
        text = text[:220] + "…"
    print(f"\033[{COLORS.get(kind, '0')}m[{rec['step']:>2}] ${rec['cost_usd']:.3f} {kind:<12}\033[0m {text}", flush=True)


def replay(run_id: str) -> None:
    path = RUNS / run_id / "trace.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        print(f"--- [{rec['step']}] {rec['t']} {rec['kind']} (${rec['cost_usd']})")
        for k, v in rec.items():
            if k not in ("t", "run", "step", "kind", "cost_usd", "prev", "sig"):
                print(f"  {k}: {v}")

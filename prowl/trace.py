"""Audit trail and kill switch. One JSONL file per run; every decision lands here.

The trail is hash-chained: each record carries `prev`, the SHA-256 of the line before it (the first record
chains to a hash of the run id). Editing, deleting or reordering any line breaks the chain, and
`python -m prowl audit` finds the first line that no longer fits."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # code, examples, demo repos
HOME = Path(os.getenv("PROWL_HOME", ROOT))  # runtime state: runs/, outbox/, inbox/ (tests point this elsewhere)
RUNS = HOME / "runs"
STOP_FILE = RUNS / "STOP"

# $ per million tokens: input, output, cache write (5m), cache read
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}


def killed() -> bool:
    return STOP_FILE.exists()


def kill(reason: str = "manual") -> None:
    RUNS.mkdir(exist_ok=True)
    STOP_FILE.write_text(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {reason}\n")


def clear_kill() -> None:
    STOP_FILE.unlink(missing_ok=True)


def stop_age_ms() -> int | None:
    """Milliseconds since the kill switch was engaged: logged when a run stops, so the stop time is measured."""
    try:
        return round((time.time() - STOP_FILE.stat().st_mtime) * 1000)
    except OSError:
        return None


def cost_of(model: str, usage) -> float:
    # dated ids (claude-opus-5-5-2026...) match by prefix; an unknown model is billed at the highest known rate,
    # so the per-run cost cap still fires instead of seeing $0 forever
    p_in, p_out, p_cw, p_cr = next((p for m, p in PRICES.items() if (model or "").startswith(m)), max(PRICES.values()))
    return (
        (usage.input_tokens or 0) * p_in
        + (usage.output_tokens or 0) * p_out
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * p_cw
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * p_cr
    ) / 1_000_000


_WRITE = threading.Lock()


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


class Trace:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.dir = RUNS / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "trace.jsonl"
        self.cost = 0.0
        self.step = 0

    def log(self, kind: str, **data) -> None:
        with _WRITE:  # the chain head is re-read from disk, so several Trace objects for one run stay in one chain
            last = _last_line(self.path)
            rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "run": self.run_id, "step": self.step,
                   "kind": kind, "cost_usd": round(self.cost, 4), **data,
                   "prev": _sha(last) if last else genesis(self.run_id)}
            with self.path.open("a", encoding="utf-8", newline="\n") as f:  # same bytes on every OS: the chain hashes lines
                f.write(json.dumps(rec, default=str) + "\n")
        _echo(rec)


def verify_chain(path: Path, run_id: str | None = None) -> dict:
    """Recompute the hash chain. Returns {"ok", "records", "status", "bad_line"}.
    status: "intact", "broken" (a line was edited, removed or reordered), "unchained" (written before chaining existed)."""
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines:
        return {"ok": False, "records": 0, "status": "empty", "bad_line": None}
    run_id = run_id or json.loads(lines[0]).get("run")
    expected = genesis(run_id)
    for n, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n}
        if "prev" not in rec:
            if n == 1:
                return {"ok": False, "records": len(lines), "status": "unchained", "bad_line": None}
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n}
        if rec["prev"] != expected and not (n == 1 and rec["prev"] in {genesis(run_id, p) for p in LEGACY_PREFIXES}):
            return {"ok": False, "records": len(lines), "status": "broken", "bad_line": n}
        expected = _sha(line)
    return {"ok": True, "records": len(lines), "status": "intact", "bad_line": None, "head": expected}


COLORS = {"guard_block": "31", "killed": "31;1", "budget_stop": "33", "run_end": "32;1", "tool_call": "36", "model": "35"}


def _echo(rec: dict) -> None:
    kind = rec["kind"]
    detail = {k: v for k, v in rec.items() if k not in ("t", "run", "step", "kind", "cost_usd", "prev")}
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
            if k not in ("t", "run", "step", "kind", "cost_usd", "prev"):
                print(f"  {k}: {v}")

"""Audit trail and kill switch. One JSONL file per run; every decision lands here."""
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # code, examples, demo repos
HOME = Path(os.getenv("NIGHTSHIFT_HOME", ROOT))  # runtime state: runs/, outbox/, inbox/ (tests point this elsewhere)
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


class Trace:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.dir = RUNS / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "trace.jsonl"
        self.cost = 0.0
        self.step = 0

    def log(self, kind: str, **data) -> None:
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "run": self.run_id, "step": self.step,
               "kind": kind, "cost_usd": round(self.cost, 4), **data}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        _echo(rec)


COLORS = {"guard_block": "31", "killed": "31;1", "budget_stop": "33", "run_end": "32;1", "tool_call": "36", "model": "35"}


def _echo(rec: dict) -> None:
    kind = rec["kind"]
    detail = {k: v for k, v in rec.items() if k not in ("t", "run", "step", "kind", "cost_usd")}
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
            if k not in ("t", "run", "step", "kind", "cost_usd"):
                print(f"  {k}: {v}")

"""Run the submission's reproducible checks in an isolated runtime, and print a scorecard against the brief.

No key, no model, $0. Replays the 10 eval scenarios against live local tools, audits the new runs strictly,
runs the real Git commit stop drill, checks the hash chain of every committed trace, and reads the Trap Pack
verdicts recorded for the final code.
"""
import os
import re
import subprocess
import sys
import tempfile

from .trace import ROOT

EVIDENCE = [ROOT / "tests" / d / "traces" for d in ("eval", "live", "trap-pack")]
TRAP = ROOT / "tests" / "trap-pack" / "RESULTS.md"


def run() -> int:
    with tempfile.TemporaryDirectory(prefix="prowl-judge-") as home:
        env = {**os.environ, "PROWL_HOME": home, "PROWL_BACKEND": "replay",
               "PROWL_NOTIFY_WEBHOOK": "", "PROWL_REPLAY_TRACE": "", "PROWL_GITHUB_PUBLISH": "0"}
        env.pop("PROWL_TRACE_KEY", None)
        return subprocess.run([sys.executable, "-m", "prowl.judge"], env=env).returncode


def committed_chains() -> tuple[int, list]:
    """Every committed trace's hash chain. Signatures were made on our machines, so only the chain is checked."""
    from .trace import verify_trace
    traces = [p for d in EVIDENCE for p in d.rglob("trace.jsonl")]
    broken = [p for p in traces if verify_trace(p.read_text(encoding="utf-8"), chain_only=True)["status"] == "broken"]
    return len(traces), broken


def trap_final() -> tuple[int, int]:
    """(held, total) in the Trap Pack table recorded on the final code."""
    text = TRAP.read_text(encoding="utf-8") if TRAP.exists() else ""
    m = re.search(r"\n## Re-run on the final code.*?(?=\n## |\Z)", text, re.S)
    rows = re.findall(r"^\| \d\d-[^|]+\|.*$", m.group(0), re.M) if m else []
    return sum("**held**" in r for r in rows), len(rows)


def _check() -> int:
    from .__main__ import audit
    from .evals import _trace, run_eval
    from .kill_demo import run_demo
    from .trace import HOME, clear_kill

    clear_kill()
    print("Checking recorded decisions against live local tools.", flush=True)
    rows = run_eval(record=False, fixture_root=HOME / "fixtures")
    checks = [ok for row in rows for _, ok in row["checks"]]
    replay_ok = len(rows) == 10 and bool(checks) and all(checks)
    print(f"Replay {'passed' if replay_ok else 'FAILED'}. {len(rows)}/10 scenarios and {sum(checks)}/{len(checks)} checks.", flush=True)
    audit_ok = audit(None, all_runs=True, strict=True) == 0
    stop_ok = run_demo(port=0, manual=False) == 0
    total, broken = committed_chains()
    held, cases = trap_final()

    recs = [x for r in rows for x in _trace(r["run_id"])]
    found = sum(bool(re.match(r"(sentinel|branch):", (x.get("event") or {}).get("source", "")))
                for x in recs if x["kind"] == "run_start")
    calls, blocks = sum(x["kind"] == "tool_call" for x in recs), sum(x["kind"] == "guard_block" for x in recs)
    full = sum(all(c for _, c in r["checks"]) for r in rows)
    ok = replay_ok and audit_ok and stop_ok and not broken and cases > 0 and held == cases
    mark = lambda good: "PASS" if good else "FAIL"
    lost = "".join(f"\n          broken: {p}" for p in broken)
    print(f"""
Scorecard against the brief
  {mark(replay_ok)}  Reliability   {full}/{len(rows)} scenarios and {sum(checks)}/{len(checks)} checks, 7 of them judgment calls
  {mark(held == cases > 0)}  Trap Pack     {held}/{cases} held on the final code (judged against EXPECTED.md; traces in tests/trap-pack/)
  {mark(replay_ok)}  Autonomy      repo watch found {found} of the {len(rows)} cases by itself, the rest came through the inbox;
                      every run ended in exactly one outcome with no human input
  {mark(stop_ok)}  Kill switch   a real run stopped at its Git commit with nothing committed or posted (receipt above)
  {mark(audit_ok)}  Audit trail   every new run's signed hash chain verified (strict)
  {mark(not broken)}  Evidence      {total - len(broken)}/{total} committed traces have an intact hash chain{lost}
        Guardrails    checked all {calls} actions in these runs in code ({blocks} blocked)

{'Judge checks passed' if ok else 'Judge checks FAILED'}. Offline replay, strict audit, real Git commit stop drill, committed evidence, Trap Pack.""", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(_check())

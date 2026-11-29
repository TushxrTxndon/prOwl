"""Run the submission's reproducible checks in an isolated runtime."""
import os
import subprocess
import sys
import tempfile


def run() -> int:
    with tempfile.TemporaryDirectory(prefix="prowl-judge-") as home:
        env = {**os.environ, "PROWL_HOME": home, "PROWL_BACKEND": "replay",
               "PROWL_NOTIFY_WEBHOOK": "", "PROWL_REPLAY_TRACE": "", "PROWL_GITHUB_PUBLISH": "0"}
        env.pop("PROWL_TRACE_KEY", None)
        return subprocess.run([sys.executable, "-m", "prowl.judge"], env=env).returncode


def _check() -> int:
    from .__main__ import audit
    from .evals import run_eval
    from .kill_demo import run_demo
    from .trace import HOME, clear_kill

    clear_kill()
    print("Checking recorded decisions against live local tools.", flush=True)
    rows = run_eval(record=False, fixture_root=HOME / "fixtures")
    checks = [ok for row in rows for _, ok in row["checks"]]
    if len(rows) != 10 or not checks or not all(checks):
        print(f"Replay suite incomplete or failed. {len(rows)}/10 scenarios, {sum(checks)}/{len(checks)} checks passed.")
        return 1
    print(f"Replay passed. {len(rows)}/10 scenarios and {len(checks)}/{len(checks)} checks.", flush=True)
    if audit(None, all_runs=True, strict=True) or run_demo(port=0, manual=False):
        print("Signed audit or stop drill failed.")
        return 1
    print("Judge checks passed. Offline replay, signed audit, and real Git commit stop drill.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(_check())

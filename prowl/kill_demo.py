"""One-command proof of the monitor's Stop button and the real commit/publish guards."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.request import Request, urlopen


def run_demo(port: int, manual: bool) -> int:
    home = tempfile.mkdtemp(prefix="prowl-kill-proof-")
    env = {**os.environ, "PROWL_HOME": home, "PROWL_SANDBOX": "host", "PROWL_SANDBOX_STRICT": "0",
           "PROWL_MAX_STEPS": "6", "PROWL_MAX_COST_USD": "1", "PROWL_NOTIFY_WEBHOOK": ""}
    env.pop("PROWL_TRACE_KEY", None)
    args = [sys.executable, "-m", "prowl.kill_demo", str(port), str(int(manual))]
    return subprocess.run(args, env=env).returncode


def _wait(predicate) -> None:
    deadline = time.monotonic() + 60
    while not predicate():
        if time.monotonic() >= deadline:
            raise RuntimeError("timed out waiting for the monitor action")
        time.sleep(0.01)


def _run_worker(port: int, manual: bool) -> int:
    from . import agent, github, trace
    from .dashboard import serve
    from .demo import make_demo_repo
    from .models import ScriptedBackend
    from .sentinel import git
    from .tools import OUTBOX, Workspace

    repo = trace.HOME / "shop"
    make_demo_repo(repo)
    git_log = trace.HOME / "git-commands.jsonl"
    os.environ["GIT_TRACE2_EVENT"] = str(git_log)
    started = trace.clear_kill()
    ready = threading.Event()
    original = Workspace._halt_if_killed
    server = serve(port)
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def press(action: str) -> None:
        request = Request(base + "/api/" + action, data=b"{}", headers={"X-Prowl-Token": server.csrf_token})
        with urlopen(request, timeout=5):
            pass

    def pause_at_commit(workspace, action):
        if action == "git commit":
            ready.set()
            _wait(trace.killed)
        return original(workspace, action)

    event = {"type": "ci_failure", "repo": str(repo), "title": "Kill switch proof", "body": "Fixture with a failing pricing test.",
             "ref": git(repo, "rev-parse", "HEAD"), "github": {"slug": "demo/sandbox", "default_branch": "main"}}
    backend = ScriptedBackend([
        {"tool": "edit_file", "args": {"path": "shop/pricing.py", "old_text": "qty > BULK_THRESHOLD",
                                        "new_text": "qty >= BULK_THRESHOLD"}},
        {"tool": "run_tests"},
        {"tool": "propose_fix", "args": {"title": "Fix fixture pricing", "explanation": "Use the inclusive threshold."}},
    ])
    try:
        # The fixture is local and trusted. The synthetic GitHub target is used only for the dispatch check after Stop.
        with patch.object(Workspace, "_halt_if_killed", pause_at_commit), ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(agent.run, {k: v for k, v in event.items() if k != "github"}, backend)
            _wait(lambda: ready.is_set() or run.done())
            if not ready.is_set():
                raise RuntimeError(f"fixture did not reach the Git commit guard ({run.result()['outcome']})")
            print("Commit staged. Press Stop everything." if manual else "Commit staged. Sending the monitor's Stop action.", flush=True)
            if not manual:
                press("kill")
            result = run.result(timeout=65)
        stopped = trace.epoch()
        print("Run stopped. Press Resume watching." if manual else "Run stopped. Sending the monitor's Resume action.", flush=True)
        if not manual:
            press("resume")
        _wait(lambda: not trace.killed())
        resumed = trace.epoch()
        run_id = result["run_id"]
        calls = []

        def count_attempt(args, payload=None):
            calls.append(args)
            raise RuntimeError("a stale publish reached the GitHub transport")

        (OUTBOX / run_id).mkdir(parents=True, exist_ok=True)
        github.publish(event, {**result, "outcome": "fix_proposed", "verified": True, "branch": f"prowl/{run_id}"},
                       gh=github.GitHub(count_attempt), live=True, run_epoch=started)
        branches = git(repo, "for-each-ref", "--format=%(refname)", "refs/heads/prowl/").splitlines()
        starts = [row for line in git_log.read_text(encoding="utf-8").splitlines()
                  if (row := json.loads(line)).get("event") == "start"]
        path = trace.RUNS / run_id / "trace.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        cancelled = {r.get("tool"): r.get("code") for r in records if r.get("kind") == "cancelled"}
        receipt = {
            "run_id": run_id,
            "stopped_after_ms": next((r.get("stopped_after_ms") for r in records if r["kind"] == "killed"), None),
            "epochs": {"start": started, "stop": stopped, "resume": resumed},
            "commit_guard": cancelled.get("propose_fix"),
            "publish_guard_after_resume": cancelled.get("github_publish"),
            "git_commits": sum("commit" in r.get("argv", []) for r in starts),
            "branches_committed": len(branches),
            "github_writes": len(calls) + sum("push" in r.get("argv", []) for r in starts),
            "drafts_written": sum(args[:3] == ["api", "-X", "POST"] for args in calls),
        }
        trace.Trace(run_id).log("kill_proof", **receipt)
        print(json.dumps(receipt, indent=2), flush=True)
        print(f"Trace preserved at {path}", flush=True)
        audited = subprocess.run([sys.executable, "-m", "prowl", "audit", str(path), "--strict"]).returncode == 0
        verified = (audited and result["outcome"] == "killed" and started < stopped < resumed
                    and receipt["stopped_after_ms"] is not None and receipt["commit_guard"] == "KILLED"
                    and receipt["publish_guard_after_resume"] == "STALE_EPOCH"
                    and not any(receipt[k] for k in ("git_commits", "branches_committed", "github_writes", "drafts_written")))
        return 0 if verified else 1
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(_run_worker(int(sys.argv[1]), bool(int(sys.argv[2]))))

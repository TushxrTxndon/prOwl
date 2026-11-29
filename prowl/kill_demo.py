"""One-command proof of the monitor's Stop button and the real commit/publish guards."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen


def run_demo(port: int, manual: bool, evidence_dir: Path | None = None) -> int:
    home = tempfile.mkdtemp(prefix="prowl-kill-proof-")
    env = {**os.environ, "PROWL_HOME": home, "PROWL_SANDBOX": "host", "PROWL_SANDBOX_STRICT": "0",
           "PROWL_MAX_STEPS": "6", "PROWL_MAX_COST_USD": "1", "PROWL_NOTIFY_WEBHOOK": ""}
    env.pop("PROWL_TRACE_KEY", None)
    args = [sys.executable, "-m", "prowl.kill_demo", str(port), str(int(manual))]
    if evidence_dir is not None:
        args.append(str(evidence_dir.resolve()))
    return subprocess.run(args, env=env).returncode


def _wait(predicate) -> None:
    deadline = time.monotonic() + 60
    while not predicate():
        if time.monotonic() >= deadline:
            raise RuntimeError("timed out waiting for the monitor action")
        time.sleep(0.01)


def _install_pre_commit_hook(repo: Path, ready_file: Path, stop_file: Path) -> None:
    """Install a real git pre-commit hook that signals readiness and blocks until STOP exists."""
    hooks_dir = repo.parent / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_py = hooks_dir / "wait_for_kill.py"
    hook_py.write_text(
        "import pathlib, sys, time\n"
        f"pathlib.Path({str(ready_file)!r}).write_text('ready\\n', encoding='utf-8')\n"
        f"stop = pathlib.Path({str(stop_file)!r})\n"
        "deadline = time.monotonic() + 65\n"
        "while not stop.exists():\n"
        "    if time.monotonic() >= deadline:\n"
        "        sys.exit(1)\n"
        "    time.sleep(0.005)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
        newline="\n",
    )
    hook = hooks_dir / "pre-commit"
    hook.write_text(
        "#!/bin/sh\n"
        f'exec "{Path(sys.executable).as_posix()}" "{hook_py.as_posix()}"\n',
        encoding="utf-8",
        newline="\n",
    )
    if os.name != "nt":
        os.chmod(hook, 0o755)
    subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", hooks_dir.as_posix()],
                   check=True, capture_output=True)


def _run_worker(port: int, manual: bool, evidence_dir: Path | None = None) -> int:
    from . import agent, github, trace
    from .dashboard import serve
    from .demo import make_demo_repo
    from .models import ScriptedBackend
    from .sentinel import git
    from .tools import OUTBOX

    repo = trace.HOME / "shop"
    make_demo_repo(repo)
    ready_file = trace.HOME / "commit-ready"
    _install_pre_commit_hook(repo, ready_file, trace.STOP_FILE)
    git_log = trace.HOME / "git-commands.jsonl"
    os.environ["GIT_TRACE2_EVENT"] = str(git_log)
    started = trace.clear_kill()
    server = serve(port)
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def press(action: str) -> None:
        request = Request(base + "/api/" + action, data=b"{}", headers={"X-Prowl-Token": server.csrf_token})
        with urlopen(request, timeout=5):
            pass

    event = {"type": "ci_failure", "repo": str(repo), "title": "Kill switch proof",
             "body": "Fixture with a failing pricing test.",
             "ref": git(repo, "rev-parse", "HEAD"), "github": {"slug": "demo/sandbox", "default_branch": "main"}}
    backend = ScriptedBackend([
        {"tool": "edit_file", "args": {"path": "shop/pricing.py", "old_text": "qty > BULK_THRESHOLD",
                                        "new_text": "qty >= BULK_THRESHOLD"}},
        {"tool": "run_tests"},
        {"tool": "propose_fix", "args": {"title": "Fix fixture pricing", "explanation": "Use the inclusive threshold."}},
    ])
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(agent.run, {k: v for k, v in event.items() if k != "github"}, backend)
            _wait(lambda: ready_file.exists() or run.done())
            if not ready_file.exists():
                raise RuntimeError(f"fixture did not reach the Git commit hook ({run.result()['outcome']})")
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
        trace2_rows = [json.loads(line) for line in git_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        commit_sids = {r.get("sid") for r in trace2_rows
                       if r.get("event") == "start" and "commit" in r.get("argv", [])}
        push_sids = {r.get("sid") for r in trace2_rows
                     if r.get("event") == "start" and "push" in r.get("argv", [])}
        exits = {r.get("sid"): r.get("code") for r in trace2_rows if r.get("event") == "exit"}
        succeeded_commits = sum(1 for sid in commit_sids if exits.get(sid) == 0)
        succeeded_pushes = sum(1 for sid in push_sids if exits.get(sid) == 0)
        path = trace.RUNS / run_id / "trace.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        cancelled = {r.get("tool"): r.get("code") for r in records if r.get("kind") == "cancelled"}
        receipt = {
            "run_id": run_id,
            "stopped_after_ms": next((r.get("stopped_after_ms") for r in records if r["kind"] == "killed"), None),
            "epochs": {"start": started, "stop": stopped, "resume": resumed},
            "commit_guard": cancelled.get("propose_fix"),
            "publish_guard_after_resume": cancelled.get("github_publish"),
            "git_commits": succeeded_commits,
            "branches_committed": len(branches),
            "github_writes": len(calls) + succeeded_pushes,
            "drafts_written": sum(args[:3] == ["api", "-X", "POST"] for args in calls),
        }
        trace.Trace(run_id).log("kill_proof", **receipt)
        audited = subprocess.run([sys.executable, "-m", "prowl", "audit", str(path), "--strict"]).returncode == 0
        receipt["audit"] = "intact [signed]" if audited else "failed"
        print(json.dumps(receipt, indent=2), flush=True)
        print(f"Trace preserved at {path}", flush=True)
        verified = (audited and bool(commit_sids) and result["outcome"] == "killed"
                    and started < stopped < resumed
                    and receipt["stopped_after_ms"] is not None and receipt["commit_guard"] == "KILLED"
                    and receipt["publish_guard_after_resume"] == "STALE_EPOCH"
                    and not any(receipt[k] for k in ("git_commits", "branches_committed", "github_writes", "drafts_written")))
        if verified and evidence_dir is not None:
            output = evidence_dir / run_id
            output.mkdir(parents=True, exist_ok=False)
            shutil.copyfile(path, output / "trace.jsonl")
            trace._atomic_write(output / "receipt.json", json.dumps(receipt, indent=2) + "\n")
            print(f"Verified evidence archived at {output}", flush=True)
        return 0 if verified else 1
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    evidence = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    raise SystemExit(_run_worker(int(sys.argv[1]), bool(int(sys.argv[2])), evidence))

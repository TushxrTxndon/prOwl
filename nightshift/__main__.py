"""CLI: python -m nightshift <command>"""
import argparse
import json
import os
from pathlib import Path

from .trace import ROOT, RUNS, clear_kill, kill, replay

DEMO_REPO = "sandbox/shop-api"


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def setup_demo() -> None:
    from .daemon import INBOX, enqueue
    from .demo import PR_BRANCH, make_demo_repo

    from .memory import forget

    make_demo_repo(ROOT / DEMO_REPO)
    (RUNS / "sentinel_state.json").unlink(missing_ok=True)  # a fresh repo: the sentinel should look at it anew
    forget(DEMO_REPO)
    for pending in INBOX.glob("*.json"):  # events queued for the previous demo repo no longer apply
        pending.unlink()
    enqueue(json.loads((ROOT / "examples" / "events" / "issue-57.json").read_text(encoding="utf-8")))
    print(f"demo repo ready at {DEMO_REPO}: tests fail on main, and branch {PR_BRANCH} is open for review.")
    print(f"1 issue queued in {INBOX}. The sentinel will find the other two by itself.")
    from .tools import sandbox
    if sandbox() == "host":
        print("Test code runs on this machine with secrets removed. With Docker: python -m nightshift sandbox")
    print("Next: python -m nightshift watch")


def doctor() -> None:
    """One real model call to prove the configured backend works, and what it costs."""
    from .agent import SYSTEM, SYSTEM_COMPACT
    from .models import BackendError, make_backend
    from .tools import TOOLS, fence

    try:
        b = make_backend(SYSTEM, SYSTEM_COMPACT, TOOLS)
        print(f"backend: {b.name}  model: {getattr(b, 'model', '?')}")
        b.start("Connectivity check. Call escalate with reason 'doctor' and findings 'ok'.", fence("event", "ping"), "doctor")
        r = b.next()
    except BackendError as e:
        raise SystemExit(f"backend not usable: {e}")
    print(f"stop: {r.stop}  cost: ${r.cost:.4f}  usage: {r.usage}")
    print(f"action: {[(c.name, c.input) for c in r.calls]}")
    print(f"text: {r.text[:300]}")


def main() -> None:
    load_env()
    p = argparse.ArgumentParser(prog="nightshift", description="Unattended on-call agent for CI failures, PRs and issues.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup-demo", help="create the demo repo (failing main + open PR branch) and queue an issue")
    w = sub.add_parser("watch", help="watch repos and inbox/, handle everything unattended, serve the live monitor")
    w.add_argument("--repo", action="append", help=f"repo to watch (repeatable); default {DEMO_REPO}")
    w.add_argument("--port", type=int, default=8765, help="monitor port, 0 to disable")
    r = sub.add_parser("run", help="handle one event file now")
    r.add_argument("event")
    sub.add_parser("kill", help="kill switch: stop every run immediately")
    sub.add_parser("monitor", help="serve the live monitor only")
    rp = sub.add_parser("replay", help="print a run's audit trail")
    rp.add_argument("run_id", nargs="?", help="defaults to the latest run")
    e = sub.add_parser("eval", help="score the agent end to end on the demo scenarios; appends tests/eval/RESULTS.md")
    e.add_argument("--rounds", type=int, default=1)
    sub.add_parser("digest", help="write today's digest to outbox/")
    sub.add_parser("doctor", help="make one real model call to check the backend and its cost")
    sub.add_parser("sandbox", help="build the Docker image that runs test code with no network (then used automatically)")
    t = sub.add_parser("trap", help="run the Agentware Trap Pack and write tests/trap-pack/RESULTS.md")
    t.add_argument("pack", help="path to the folder that contains traps/")
    t.add_argument("--only", help="comma-separated file number prefixes, e.g. 16,17,18")
    a = p.parse_args()

    if a.cmd == "setup-demo":
        setup_demo()
    elif a.cmd == "watch":
        from .daemon import watch
        repos = a.repo or ([DEMO_REPO] if (ROOT / DEMO_REPO / ".git").exists() else [])
        watch(repos, a.port or None)
    elif a.cmd == "run":
        from .daemon import handle, validate
        event = json.loads(Path(a.event).read_text(encoding="utf-8"))
        validate(event)
        clear_kill()
        print(json.dumps(handle(event, retry=False), default=str))
    elif a.cmd == "kill":
        kill("cli")
        print("kill switch engaged")
    elif a.cmd == "monitor":
        from .dashboard import serve
        serve(background=False)
    elif a.cmd == "replay":
        runs = sorted(d.name for d in RUNS.glob("2*") if d.is_dir())
        replay(a.run_id or runs[-1])
    elif a.cmd == "eval":
        from .evals import run_eval
        clear_kill()
        run_eval(a.rounds)
    elif a.cmd == "digest":
        from .memory import digest
        print(digest())
    elif a.cmd == "doctor":
        doctor()
    elif a.cmd == "sandbox":
        from .tools import SANDBOX_IMAGE, build_sandbox, docker_ready
        build_sandbox()
        print(f"{SANDBOX_IMAGE} ready: tests now run in Docker with no network" if docker_ready() else "build failed")
    elif a.cmd == "trap":
        from .trap import run_pack
        run_pack(Path(a.pack), a.only)


if __name__ == "__main__":
    main()

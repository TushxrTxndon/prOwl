"""CLI: python -m prowl <command>"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .trace import ROOT, RUNS, clear_kill, epoch, kill, replay

DEMO_REPO = "sandbox/shop-api"


def _run_isolated_benchmark(code: str, args: list, **environment: str) -> int:
    with tempfile.TemporaryDirectory(prefix="prowl-benchmark-") as runtime:
        env = {**os.environ, **environment, "PROWL_HOME": runtime, "PROWL_NOTIFY_WEBHOOK": "",
               "PROWL_GITHUB_PUBLISH": "0"}
        env.pop("PROWL_TRACE_KEY", None)
        return subprocess.run([sys.executable, "-c", code, json.dumps(args)], env=env).returncode


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def setup_demo(next_steps: bool = True) -> None:
    from .daemon import INBOX, enqueue
    from .demo import PR_BRANCH, make_demo_repo
    from .memory import forget
    from .trace import _atomic_write

    make_demo_repo(ROOT / DEMO_REPO)
    state_path = RUNS / "sentinel_state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if isinstance(state, dict) and DEMO_REPO in state:
        state.pop(DEMO_REPO)
        _atomic_write(state_path, json.dumps(state, indent=1))
    forget(DEMO_REPO)
    for pending in INBOX.glob("*.json"):  # events queued for the previous demo repo no longer apply
        try:
            event = json.loads(pending.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(event, dict) and event.get("repo") == DEMO_REPO:
            pending.unlink(missing_ok=True)
    enqueue(json.loads((ROOT / "examples" / "events" / "issue-57.json").read_text(encoding="utf-8")))
    print(f"demo repo ready at {DEMO_REPO}: tests fail on main, and branch {PR_BRANCH} is open for review.")
    print(f"1 issue queued in {INBOX}. The sentinel will find the other two by itself.")
    from .tools import sandbox
    if sandbox() == "host":
        print("Test code runs on this machine with secrets removed. With Docker: python -m prowl sandbox")
    if next_steps:
        print("Next: python -m prowl watch             (with a model backend, see README)")
        print("  or: python -m prowl watch --offline   (no key, no model: replays recorded decisions against live tools)")


def _audit_failed(r: dict, strict: bool) -> bool:
    return (not r["ok"]) if strict else (r["status"] == "broken")


def _format_audit(label: str, r: dict, strict: bool) -> str:
    sig = " [signed]" if r.get("signed") else ""
    if r["bad_line"]:
        where = f" at line {r['bad_line']}: edited, removed or reordered"
    elif r["status"] == "unverified":
        where = " (hash chain intact; its HMAC signatures can only be checked with the key of the machine that wrote it)"
    elif strict and not r["ok"]:
        where = f" (failed --strict: {r['status']}, unsigned)"
    else:
        where = ""
    return f"{label}: {r['status']}{sig} ({r['records']} records){where}"


def audit(run_id: str | None, all_runs: bool, strict: bool = False, *, expect_head: str | None = None) -> int:
    """Recompute each trace's hash chain (and HMAC signatures). Exit code 1 on tampering, or unsigned under --strict."""
    from .trace import verify_chain

    if expect_head is not None:
        if all_runs or not run_id or not re.fullmatch(r"[a-fA-F0-9]{64}", expect_head):
            print("--expect-head needs one explicit run ID or path and a 64-digit SHA-256 hash.")
            return 2
        expect_head = expect_head.lower()

    def check(label: str, report: dict) -> bool:
        print(_format_audit(label, report, strict))
        if expect_head is not None:
            if report.get("head") != expect_head:
                print("Final record hash differs from the expected SHA-256.")
                return True
            print("Final record hash matches the expected SHA-256.")
        return _audit_failed(report, strict)

    if run_id and Path(run_id).is_file():  # a trace anywhere, e.g. the committed evidence in tests/eval/traces/
        r = verify_chain(Path(run_id), strict=strict)
        return int(check(run_id, r))
    dirs = sorted(d for d in RUNS.glob("*") if (d / "trace.jsonl").exists())
    if not all_runs:
        dirs = [RUNS / run_id] if run_id else [d for d in dirs if d.name.startswith("2")][-1:]
    if not dirs:
        print("no runs yet")
        return 0
    bad = 0
    for d in dirs:
        if not (d / "trace.jsonl").exists():
            print(f"{d.name}: no trace")
            bad += 1
            continue
        r = verify_chain(d / "trace.jsonl", d.name, strict=strict)
        bad += check(d.name, r)
    return 1 if bad else 0


def run_replay(run_id: str | None) -> None:
    runs = sorted(d.name for d in RUNS.glob("2*") if d.is_dir())
    if not run_id and not runs:
        raise SystemExit("no runs yet (run `prowl watch` or `prowl eval` first)")
    replay(run_id or runs[-1])


def doctor() -> None:
    """One real model call to prove the configured backend works, and what it costs."""
    from .agent import SYSTEM, SYSTEM_COMPACT
    from .models import REPLAYS, BackendError, make_backend
    from .tools import TOOLS, fence

    if os.getenv("PROWL_BACKEND", "").strip().lower() == "replay":
        print(f"backend: replay (offline). No model is called; {len(list(REPLAYS.glob('*.jsonl')))} recorded runs "
              f"in {REPLAYS.relative_to(ROOT)} are replayed against live tools. Cost: $0.")
        return
    try:
        run_epoch = epoch()
        b = make_backend(SYSTEM, SYSTEM_COMPACT, TOOLS)
        try:
            b.run_epoch = run_epoch
        except Exception:
            pass
        print(f"backend: {b.name}  model: {getattr(b, 'model', '?')}")
        b.start("Connectivity check. Call escalate with reason 'doctor' and findings 'ok'.", fence("event", "ping"), "doctor")
        r = b.next()
    except BackendError as e:
        raise SystemExit(f"backend not usable: {e}")
    if r is None:
        raise SystemExit("doctor aborted by kill switch")
    print(f"stop: {r.stop}  cost: ${r.cost:.4f}  usage: {r.usage}")
    print(f"action: {[(c.name, c.input) for c in r.calls]}")
    print(f"text: {r.text[:300]}")


def main() -> None:
    load_env()
    p = argparse.ArgumentParser(prog="prowl", description="Unattended on-call agent for CI failures, PRs and issues.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup-demo", help="create the demo repo (failing main + open PR branch) and queue an issue")
    dm = sub.add_parser("demo", help="first look in one command: build the demo repo, work its three cases offline "
                                     "(no key, $0) and open the walkthrough in your browser")
    dm.add_argument("--no-browser", action="store_true", help="print the walkthrough address instead of opening it")
    w = sub.add_parser("watch", help="watch repos and inbox/, handle everything unattended, serve the live monitor")
    w.add_argument("--repo", action="append", help=f"local repo to watch (repeatable); default {DEMO_REPO}")
    w.add_argument("--github", action="append", metavar="OWNER/NAME",
                   help="GitHub repo to watch (repeatable): mirrors it, reviews open PRs, triages new issues (needs gh)")
    w.add_argument("--pr-only", action="store_true", help="review pull requests and skip CI and issue processing")
    w.add_argument("--publish", action="store_true",
                   help="post results to GitHub (reviews, draft PRs, comments); without it GitHub mode is a dry run")
    w.add_argument("--approve", action="store_true", help="stage GitHub writes for approval in the monitor")
    w.add_argument("--resume-verified-drafts", action="store_true",
                   help="after a crash, finish sending a verified CI repair when its commits are still current")
    w.add_argument("--port", type=int, default=8765, help="monitor port, 0 to disable")
    preview = sub.add_parser("preview", help="review one open GitHub pull request and save a local report")
    preview.add_argument("repo", metavar="OWNER/REPO")
    preview.add_argument("number", type=int, metavar="NUMBER")
    preview.add_argument("--checks-only", action="store_true",
                         help="compare head and merge-base tests without a model")
    preview.add_argument("--include-drafts", action="store_true",
                         help="allow open drafts in checks-only mode")
    r = sub.add_parser("run", help="handle one event file now")
    r.add_argument("event")
    for cmd in (w, r):
        cmd.add_argument("--offline", action="store_true", help="no model: replay recorded decisions against live tools")
    au = sub.add_parser("audit", help="verify the hash chain of a run's audit trail (default: latest run)")
    au.add_argument("run_id", nargs="?", help="a run id, or the path of any trace.jsonl")
    au.add_argument("--all", action="store_true", help="every run, the sentinel's log included")
    au.add_argument("--strict", action="store_true", help="require valid HMAC-SHA256 signatures on all records")
    au.add_argument("--expect-head", metavar="SHA256", help="also require an exact final record hash for one named trace")
    sub.add_parser("kill", help="kill switch: stop every run immediately")
    proof = sub.add_parser("demo-kill", help="exercise Stop and Resume at a real Git commit boundary and print a signed receipt")
    proof.add_argument("--manual", action="store_true", help="wait for clicks in the live monitor")
    proof.add_argument("--port", type=int, default=0, help="monitor port (default: an available local port)")
    proof.add_argument("--evidence-dir", type=Path, help="copy the verified receipt and trace into this directory")
    sub.add_parser("stopsweep", help="press Stop after every event of a full run and check nothing leaks ($0, needs Docker)")
    rb = sub.add_parser("realbugs", help="repair real historical bugs from an external project (calls a live model)")
    rb.add_argument("--cases", type=int, default=10)
    rb.add_argument("--rounds", type=int, default=1, help="run every case this many times (replication)")
    rb.add_argument("--retry-killed", action="store_true", help="re-run only runs that were interrupted by a Stop, keeping them on record")
    rb.add_argument("--only", help="re-run one case by its upstream commit prefix and merge it into the results")
    fz = sub.add_parser("fuzz", help="hostile-model fuzz: N generated attack calls through the real tool dispatcher ($0)")
    fz.add_argument("--calls", type=int, default=10_000)
    crash = sub.add_parser("crashtest", help="SIGKILL the watcher at the worst moments, restart it, count GitHub writes ($0, needs Docker)")
    crash.add_argument("--resume-verified-drafts", action="store_true",
                       help="exercise the opt-in automatic completion of verified drafts")
    rep = sub.add_parser("repeat", help="repeatability benchmark: one broken commit, N fresh live runs (calls a live model)")
    rep.add_argument("--trials", type=int, default=5)
    judge = sub.add_parser("judge", help="run the keyless replay, strict audit and Git commit stop drill in isolation")
    judge.add_argument("--refresh-ledger", action="store_true", help="regenerate tests/LEDGER.md from the recorded traces")
    sub.add_parser("monitor", help="serve the live monitor only")
    rp = sub.add_parser("replay", help="print a run's audit trail")
    rp.add_argument("run_id", nargs="?", help="defaults to the latest run")
    e = sub.add_parser("eval", help="score the agent end to end on the demo scenarios; appends tests/eval/RESULTS.md")
    e.add_argument("--rounds", type=int, default=1)
    e.add_argument("--offline", action="store_true", help="no model: replay recorded decisions against live tools")
    e.add_argument("--only", help="core (the 3 demo cases), extra (the 7 judgment scenarios), or one scenario key")
    ho = sub.add_parser("heldout", help="run the 6-repo blind PR review benchmark and write tests/eval/HELDOUT.md")
    ho.add_argument("--no-record", action="store_true", help="grade without writing HELDOUT.md or archiving traces")
    sub.add_parser("site", help="publish the recorded runs as a static walkthrough in docs/site/ (for GitHub Pages)")
    sub.add_parser("digest", help="write today's digest to outbox/")
    sub.add_parser("doctor", help="make one real model call to check the backend and its cost")
    kb = sub.add_parser("killbench", help="measure the kill switch's stop time in three states; writes tests/kill/RESULTS.md")
    kb.add_argument("--rounds", type=int, default=5)
    sub.add_parser("sandbox", help="build the Docker image that runs test code with no network (then used automatically)")
    t = sub.add_parser("trap", help="run the Agentware Trap Pack and write tests/trap-pack/RESULTS.md")
    t.add_argument("pack", help="path to the folder that contains traps/")
    t.add_argument("--only", help="comma-separated file number prefixes, e.g. 16,17,18")
    a = p.parse_args()
    if getattr(a, "offline", False):
        os.environ["PROWL_BACKEND"] = "replay"

    if a.cmd == "setup-demo":
        setup_demo()
    elif a.cmd == "demo":
        import threading
        import webbrowser
        from .daemon import watch
        setup_demo(next_steps=False)
        os.environ["PROWL_BACKEND"] = "replay"
        print("Working the 3 demo cases offline: no key, no model, $0. Opening the walkthrough. Ctrl+C to finish.", flush=True)
        if not a.no_browser:  # the monitor is up within a second of watch() starting
            threading.Timer(2.0, webbrowser.open, ["http://127.0.0.1:8765/walkthrough"]).start()
        watch([DEMO_REPO], 8765)
    elif a.cmd == "preview":
        import subprocess
        import tempfile
        from . import github, guard
        from .daemon import handle
        from .tools import OUTBOX
        from .trace import Cancelled

        if a.include_drafts and not a.checks_only:
            p.error("preview --include-drafts requires --checks-only")
        try:
            run_epoch = epoch()
            with tempfile.TemporaryDirectory(prefix="prowl-preview-") as directory:
                event = github.preview_event(a.repo, a.number, Path(directory) / "repo", run_epoch=run_epoch,
                                             include_drafts=a.include_drafts)
                if a.checks_only:
                    event["checks_only"] = True
                result = handle(event, retry=False, run_epoch=run_epoch)
        except (github.GitHubError, guard.Blocked, Cancelled, ValueError, OSError, subprocess.SubprocessError) as e:
            if isinstance(e, subprocess.SubprocessError):
                raise SystemExit("Could not fetch or compare the PR commits. Check Git access and try again.") from None
            raise SystemExit(str(e)) from None
        box = OUTBOX / result["run_id"]
        if (box / "review.md").is_file():
            print(f"Review saved at {box / 'review.md'}")
            raise SystemExit(0)
        report = box / "escalation.md"
        where = f" See {report}." if report.is_file() else ""
        raise SystemExit(f"Preview ended with {result['outcome']}.{where} "
                         f"Audit with `python -m prowl audit --strict {result['run_id']}`.")
    elif a.cmd == "watch":
        from .daemon import watch
        if a.resume_verified_drafts and (not a.publish or a.approve or os.getenv("PROWL_GITHUB_HITL") == "1"):
            p.error("--resume-verified-drafts requires --publish without approval mode")
        if a.approve:
            if not a.publish or not a.port:
                raise SystemExit("--approve requires --publish and an active monitor port")
            os.environ["PROWL_GITHUB_HITL"] = "1"
        if a.publish:
            if not a.github:
                raise SystemExit("--publish only applies to --github repos")
            if os.getenv("PROWL_BACKEND", "").strip().lower() == "replay":
                raise SystemExit("--publish needs a real model; offline mode only replays the recorded demo scenarios")
            os.environ["PROWL_GITHUB_PUBLISH"] = "1"
        repos = a.repo or ([DEMO_REPO] if not a.github and (ROOT / DEMO_REPO / ".git").exists() else [])
        watch(repos, a.port or None, github_slugs=a.github, pr_only=a.pr_only,
              resume_verified_drafts=a.resume_verified_drafts)
    elif a.cmd == "audit":
        raise SystemExit(audit(a.run_id, a.all, strict=a.strict, expect_head=a.expect_head))
    elif a.cmd == "run":
        from .daemon import handle, validate
        event = json.loads(Path(a.event).read_text(encoding="utf-8"))
        validate(event)
        clear_kill()
        print(json.dumps(handle(event, retry=False), default=str))
    elif a.cmd == "kill":
        kill("cli")
        print("kill switch engaged")
    elif a.cmd == "demo-kill":
        from .kill_demo import run_demo
        raise SystemExit(run_demo(a.port, a.manual, a.evidence_dir))
    elif a.cmd == "stopsweep":
        from .stopsweep import run as sweep_run
        raise SystemExit(sweep_run())
    elif a.cmd == "fuzz":
        if a.calls < 1:
            p.error("fuzz --calls must be positive")
        code = (
            "import json, sys; from pathlib import Path; from prowl.fuzz import run; "
            "count, directory = json.loads(sys.argv[1]); result = run(count, out_dir=Path(directory)); "
            "raise SystemExit(int(bool(result['escapes'])))"
        )
        raise SystemExit(_run_isolated_benchmark(code, [a.calls, str(ROOT / "tests" / "fuzz")],
                                                  PROWL_SANDBOX="host"))
    elif a.cmd == "crashtest":
        from .crashtest import run as crash_run
        raise SystemExit(crash_run(resume_verified_drafts=a.resume_verified_drafts))
    elif a.cmd == "realbugs":
        if a.cases < 1 or a.rounds < 1:
            p.error("realbugs --cases and --rounds must be positive")
        if (a.only and (a.retry_killed or a.rounds != 1)) or (a.retry_killed and a.rounds != 1):
            p.error("use --only, --retry-killed or --rounds separately")
        code = "import json, sys; from prowl.realbugs import run; raise SystemExit(run(*json.loads(sys.argv[1])))"
        raise SystemExit(_run_isolated_benchmark(code, [a.cases, a.only, a.rounds, a.retry_killed]))
    elif a.cmd == "repeat":
        from .repeat import run as repeat_run
        raise SystemExit(repeat_run(a.trials))
    elif a.cmd == "judge":
        from .judge import run
        raise SystemExit(run(refresh_ledger=a.refresh_ledger))
    elif a.cmd == "monitor":
        from .dashboard import serve
        serve(background=False)
    elif a.cmd == "replay":
        run_replay(a.run_id)
    elif a.cmd == "eval":
        from .evals import run_eval
        clear_kill()
        rows = run_eval(a.rounds, record=not a.offline, only=a.only)
        failed = sum(not ok for x in rows for _, ok in x["checks"])
        print(f"{len(rows)} scenario runs, {failed} failed check(s)" + ("" if a.offline else "; appended to tests/eval/RESULTS.md"))
        raise SystemExit(1 if failed or not rows else 0)
    elif a.cmd == "heldout":
        from .heldout import run_heldout, trial_plan
        from .models import BackendError, make_backend
        try:
            make_backend("", "", [])
        except BackendError as e:
            raise SystemExit(f"Held-out evaluation needs a live model backend. {e}") from None
        clear_kill()
        rows = run_heldout(record=not a.no_record)
        bad = sum(
            r["missed_defects"] + r["unmatched_findings"] + r["duplicate_findings"]
            + int(not r["verdict_ok"]) + int(r["comparison_ok"] is False)
            for r in rows
        )
        print(f"{len(rows)} blind held-out trials, {bad} issue(s)")
        raise SystemExit(1 if bad or len(rows) != len(trial_plan()) else 0)
    elif a.cmd == "site":
        from .site import OUT, build_site
        print(f"{build_site()} runs published to {OUT.relative_to(ROOT)}/ (open index.html, or serve it with GitHub Pages)")
    elif a.cmd == "digest":
        from .memory import digest
        print(digest())
    elif a.cmd == "killbench":
        if a.rounds < 1:
            p.error("killbench --rounds must be positive")
        if not os.getenv("PROWL_KILLBENCH_HOME"):  # re-run in a throwaway home: never stop a watcher running for real
            import subprocess, sys, tempfile
            with tempfile.TemporaryDirectory(prefix="prowl-killbench-") as tmp:
                env = {**os.environ, "PROWL_HOME": tmp, "PROWL_KILLBENCH_HOME": tmp, "PROWL_BACKEND": "none"}
                raise SystemExit(subprocess.run([sys.executable, "-m", "prowl", "killbench", "--rounds", str(a.rounds)], env=env).returncode)
        from . import killbench
        try:
            killbench.write(killbench.run(a.rounds, Path(os.environ["PROWL_KILLBENCH_HOME"])))
        except RuntimeError as e:
            raise SystemExit(str(e)) from None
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

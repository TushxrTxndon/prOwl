"""Crash test: the watcher process is SIGKILLed at the worst moments, restarted, and its writes counted.

The real watcher loop (`daemon.watch`) runs as its own process on a demo repository with a real Git remote.
It takes a failing-CI event from its inbox and fixes it (model decisions scripted, Git, Docker tests,
verification and the publisher real; GitHub replaced by a transport that logs every write to a file).
At each crash point the process kills itself with SIGKILL, so no cleanup code runs: the same as a power cut
or an OOM kill. A fresh watcher process is then started on the same state, exactly as a person would.

Crash points: mid-run (after the first test result), after the run committed its fix, after the
independent re-test, after the branch push was dispatched, and after GitHub accepted the draft PR but before
prOwl recorded that. For each one the test checks that the event is finished after the restart, and that
GitHub never received a second draft PR.

    python -m prowl crashtest      # $0, no model, needs Docker, about two minutes
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

OUT_DIR = Path(__file__).resolve().parent.parent / "tests" / "restart"
POINTS = [
    ("tool_result", "mid-run, after the first test result"),
    ("run_end", "after the run committed its fix branch"),
    ("independent_verification", "after the clean-checkout re-test, before publishing"),
    ("github_dispatch", "after the branch push was dispatched"),
    ("pr_accepted", "after GitHub accepted the draft PR, before prOwl recorded it"),
]
SCRIPT = [
    {"tool": "run_tests"},
    {"tool": "edit_file", "args": {"path": "shop/pricing.py", "old_text": "qty > BULK_THRESHOLD", "new_text": "qty >= BULK_THRESHOLD"}},
    {"tool": "run_tests"},
    {"tool": "propose_fix", "args": {"title": "Fix bulk discount threshold", "explanation": "10 or more items get the discount."}},
]
AMBIGUOUS_DRAFT = ("draft_dispatch", "after draft intent was journaled, before the API call")


def _env(home: str, resume_verified_drafts: bool = False) -> dict:
    env = {**os.environ, "PROWL_HOME": home, "PROWL_SANDBOX": "docker", "PROWL_SANDBOX_STRICT": "1", "PROWL_MAX_STEPS": "8",
           "PROWL_NOTIFY_WEBHOOK": "", "PROWL_GITHUB_HITL": "0", "PROWL_GITHUB_PUBLISH": "1", "PROWL_BACKEND": "auto",
           "CRASH_AT": "", "CRASH_RESUME_DRAFTS": "1" if resume_verified_drafts else "0"}
    env.pop("PROWL_TRACE_KEY", None)
    return env


def run(*, resume_verified_drafts: bool = False) -> int:
    rows = []
    points = [*POINTS, AMBIGUOUS_DRAFT] if resume_verified_drafts else POINTS
    for point, label in points:
        home = tempfile.mkdtemp(prefix="prowl-crash-")
        env = _env(home, resume_verified_drafts=resume_verified_drafts)
        subprocess.run([sys.executable, "-m", "prowl.crashtest", "setup"], env=env, check=True)
        first = subprocess.run([sys.executable, "-m", "prowl.crashtest", "watch"], env={**env, "CRASH_AT": point}, timeout=300,
                               capture_output=True, text=True)
        crashed = first.returncode == -signal.SIGKILL
        writes_before = _writes(home)
        second = subprocess.Popen([sys.executable, "-m", "prowl.crashtest", "watch"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        deadline, finished = time.time() + 240, False
        while time.time() < deadline:
            if list((Path(home) / "inbox" / "done").glob("*.json")):
                finished = True
                time.sleep(1.5)
                break
            time.sleep(0.5)
        os.killpg(second.pid, signal.SIGKILL)
        second.wait()
        writes = _writes(home)
        prs = [w for w in writes if w.get("what", "").endswith("/pulls")]
        pushed = subprocess.run(["git", "--git-dir", str(Path(home) / "remote.git"), "for-each-ref", "--format=%(refname:short)",
                                 "refs/heads/prowl/"], capture_output=True, text=True).stdout.split()
        statuses = []
        for j in (Path(home) / "outbox").glob("*/github.json"):
            statuses += [f"{a.get('what', '')[:20]}: {a.get('status')}{' (' + a['delivery'] + ')' if a.get('delivery') else ''}"
                         for a in json.loads(j.read_text())]
        pending = any("dry-run" in s for s in statuses) and not prs
        row = {"point": point, "label": label, "crashed": crashed, "prs_before_restart": len([w for w in writes_before if w.get("what", "").endswith("/pulls")]),
               "event_finished": finished, "draft_prs": len(prs), "branches_pushed": len(pushed), "held_for_approval": pending,
               "journal": sorted(set(statuses))}
        confirmed = any(status.startswith("open a draft PR from: done") for status in statuses)
        row["ok"] = crashed and finished and len(prs) <= 1 and (len(prs) == 1 or pending)
        if point == "pr_accepted":
            row["ok"] = row["ok"] and row["prs_before_restart"] == 1 and confirmed
        if resume_verified_drafts:
            if point == "draft_dispatch":
                row["ok"] = crashed and finished and len(pushed) == 1 and not prs and any(
                    "(unknown)" in status and status.startswith("open a draft PR from:") for status in statuses)
            else:
                row["ok"] = row["ok"] and len(prs) == 1 and len(pushed) == 1
        rows.append(row)
        print(f"crash {point:25s} crashed={crashed} finished={finished} draft PRs={len(prs)} pushed={len(pushed)} "
              f"held={pending} {'OK' if row['ok'] else 'FAIL'}", flush=True)
    out_dir = OUT_DIR / "autonomous" if resume_verified_drafts else OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    _write_md(rows, out_dir, resume_verified_drafts)
    return 0 if all(r["ok"] for r in rows) else 1


def _writes(home: str) -> list[dict]:
    f = Path(home) / "github_writes.jsonl"
    return [json.loads(l) for l in f.read_text().splitlines() if l.strip()] if f.exists() else []


def _write_md(rows: list[dict], out_dir: Path, resume_verified_drafts: bool) -> None:
    import platform
    ok = sum(r["ok"] for r in rows)
    flag = " --resume-verified-drafts" if resume_verified_drafts else ""
    recovery_rule = (
        "The opted-in watcher finishes known unsent verified repairs. An uncertain draft delivery without an exact "
        "remote receipt stays blocked with zero resend attempts."
        if resume_verified_drafts else
        "Only read-only checks run during recovery. An unsent publication can wait for approval in the monitor."
    )
    lines = [
        "# Crash and restart: the watcher killed at the worst moments",
        "",
        f"Generated by `python -m prowl crashtest{flag}` ($0, no model). The real watcher loop runs as its own process and fixes a "
        "failing-CI event from its inbox: Git, the tests (Docker, no network), the independent re-test and the publisher are real; "
        "model decisions are scripted, and GitHub is a real local Git remote plus a transport that logs every write. At each crash "
        "point the process kills itself with **SIGKILL**, so no cleanup code runs, the same as a power cut or an out-of-memory kill. "
        "Then a fresh watcher process starts on the same state, exactly as a person would restart it.",
        "",
        f"Measured {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} on {platform.system()} {platform.release()}.",
        "",
        f"**Result: {ok} of {len(rows)} crash checks passed.** A point passes when the restarted watcher finishes the event and "
        "the transport never receives a second draft PR. The accepted-draft case also requires a confirmed receipt after restart. "
        f"{recovery_rule}",
        "",
        "| Crash point | Killed | Event finished after restart | Draft PRs on GitHub | Held for approval | Publication journal after restart | Pass |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(f"| {r['label']} | {'yes' if r['crashed'] else 'no'} | {'yes' if r['event_finished'] else '**no**'} | "
                     f"{r['draft_prs']} | {'yes' if r['held_for_approval'] else 'no'} | {'; '.join(r['journal']) or 'none'} | "
                     f"{'yes' if r['ok'] else '**no**'} |")
    lines += [
        "",
        "How it works: every inbox event is claimed into `inbox/in_progress/` before it runs, so a crash leaves it recoverable; on start "
        "the watcher moves claimed events back to the queue. Just before publishing, the run's result is checkpointed. After a crash, "
        "a checkpointed event is never run again from scratch. The watcher restores the journal and checks the remote for positive "
        "evidence of a push or the exact draft PR. Other uncertain writes remain flagged for inspection.",
        "",
    ]
    (out_dir / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def _setup() -> None:
    from . import daemon, trace
    from .demo import make_demo_repo
    from .sentinel import git
    home = trace.HOME
    repo, remote = home / "shop", home / "remote.git"
    make_demo_repo(repo)
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    daemon.enqueue({"type": "ci_failure", "repo": str(repo), "title": "Tests fail on main (crash test)",
                    "body": "test_bulk_discount fails: 10 mugs should get the bulk discount.",
                    "signature": "tests/test_pricing.py::test_bulk_discount", "ref": git(repo, "rev-parse", "HEAD"),
                    "github": {"slug": "demo/sandbox", "default_branch": "main"}}, "crash")


def _watch() -> None:
    from . import agent, daemon, github, trace
    from .models import ScriptedBackend
    crash_at = os.getenv("CRASH_AT", "")
    log = trace.HOME / "github_writes.jsonl"
    die = lambda: os.kill(os.getpid(), signal.SIGKILL)

    def transport(args, payload=None):
        if args[:3] == ["api", "-X", "POST"]:
            receipt = {"html_url": "https://github.com/demo/sandbox/pull/1", "number": 1}
            if args[3].endswith("/pulls"):
                commit = subprocess.check_output(
                    ["git", "--git-dir", str(trace.HOME / "remote.git"), "rev-parse", payload["head"]], text=True
                ).strip()
                receipt.update(body=payload["body"], base={"ref": payload["base"]},
                               head={"ref": payload["head"], "sha": commit, "repo": {"full_name": "demo/sandbox"}})
            with open(log, "a") as f:
                f.write(json.dumps({"what": args[3], "pid": os.getpid(), "receipt": receipt}) + "\n")
            if crash_at == "pr_accepted" and args[3].endswith("/pulls"):
                die()   # GitHub has the draft PR; prOwl has not recorded it
            return json.dumps(receipt)
        if args[1].startswith("repos/demo/sandbox/pulls?"):
            return json.dumps([w["receipt"] for w in _writes(str(trace.HOME)) if w["what"].endswith("/pulls")])
        return json.dumps({"state": "open", "draft": True})
    github.GitHub.__init__.__defaults__ = (transport,)
    agent.make_backend = lambda *a, **k: ScriptedBackend([dict(s) for s in SCRIPT])
    orig_log = trace.Trace.log

    def log_then_maybe_crash(self, kind, **kw):
        out = orig_log(self, kind, **kw)
        if kind == crash_at or (crash_at == "draft_dispatch" and kind == "github_dispatch"
                                and kw["what"].startswith("open a draft PR from")):
            die()
        return out
    trace.Trace.log = log_then_maybe_crash
    # Discovery is injected by _setup. Give the watcher an explicit transport-free subscription to that repository.
    github.GitHubWatcher = lambda *a, **kw: SimpleNamespace(repos=[], poll=lambda: None)
    daemon.watch([], None, poll_s=0.2, github_slugs=["demo/sandbox"],
                 resume_verified_drafts=os.getenv("CRASH_RESUME_DRAFTS") == "1")


if __name__ == "__main__":
    {"setup": _setup, "watch": _watch}[sys.argv[1]]()

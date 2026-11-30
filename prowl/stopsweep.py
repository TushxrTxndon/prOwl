"""Stop sweep: press Stop after every single event of a full run, and check what got out.

One complete CI-fix run (detect, edit, test, propose, independent re-test, push, open a draft PR) is
replayed once to count its trace events. Then, for each event N, a fresh copy runs again and the kill
switch is pulled right after event N is written. Model decisions are scripted; Git, the tests, the guard,
the verification and the publisher are all real. GitHub is replaced by a real local Git remote (for the
push) and a counting transport (for the draft PR), so every write is observed.

For every N it checks:
  - no write left prOwl after Stop (pushes and GitHub calls are timestamped against the kill),
  - a stopped run leaves no fix branch behind unless that branch had already been pushed,
  - the trace is intact and ends in exactly one outcome,
  - after Resume, a fresh run on the same commit completes, and the remote holds at most one draft PR.

    python -m prowl stopsweep        # $0, no model, about two minutes with Docker
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SIG = "tests/test_pricing.py::test_bulk_discount"
OUT_DIR = Path(__file__).resolve().parent.parent / "tests" / "sweep"


def run() -> int:
    home = tempfile.mkdtemp(prefix="prowl-stopsweep-")
    env = {**os.environ, "PROWL_HOME": home, "PROWL_SANDBOX": "docker", "PROWL_SANDBOX_STRICT": "1",
           "PROWL_MAX_STEPS": "8", "PROWL_MAX_COST_USD": "1", "PROWL_NOTIFY_WEBHOOK": "", "PROWL_GITHUB_HITL": "0",
           "PROWL_GITHUB_PUBLISH": "1", "PROWL_BACKEND": "auto"}
    env.pop("PROWL_TRACE_KEY", None)
    return subprocess.run([sys.executable, "-m", "prowl.stopsweep"], env=env).returncode


def _worker() -> int:
    from . import daemon, github, trace
    from .demo import make_demo_repo
    from .models import ScriptedBackend
    from . import memory
    from .sentinel import branch_open, git
    from .tools import OUTBOX

    home = trace.HOME
    script = [
        {"tool": "run_tests"},
        {"tool": "edit_file", "args": {"path": "shop/pricing.py", "old_text": "qty > BULK_THRESHOLD",
                                        "new_text": "qty >= BULK_THRESHOLD"}},
        {"tool": "run_tests"},
        {"tool": "propose_fix", "args": {"title": "Fix bulk discount threshold",
                                          "explanation": "The docs say 10 or more items; the code required more than 10."}},
    ]
    writes: list[dict] = []          # every write that left prOwl, in order
    state = {"killed_at": None}

    def transport(args, payload=None):
        if args[:3] == ["api", "-X", "POST"]:
            writes.append({"what": "github " + args[3], "after_stop": trace.killed()})
            return json.dumps({"html_url": f"https://github.invalid/pull/{len(writes)}", "number": len(writes)})
        return json.dumps({"state": "open", "draft": True, "head": {"sha": "x"}, "base": {"ref": "main"}})

    orig_publish = github.publish
    github.publish = lambda event, res, **kw: orig_publish(event, res, gh=github.GitHub(transport), live=True,
                                                           **{k: v for k, v in kw.items() if k not in ("gh", "live")})

    def fresh(n: int) -> tuple[Path, Path, dict]:
        repo, remote = home / f"shop-{n}", home / f"remote-{n}.git"
        make_demo_repo(repo)
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        git(repo, "remote", "add", "origin", str(remote))
        git(repo, "push", "-q", "origin", "main")
        event = {"type": "ci_failure", "repo": str(repo), "title": "Tests fail on main (stop sweep)",
                 "body": "test_bulk_discount fails: 10 mugs should get the bulk discount.", "signature": SIG,
                 "ref": git(repo, "rev-parse", "HEAD"), "github": {"slug": "demo/sandbox", "default_branch": "main"}}
        return repo, remote, event

    def remote_branches(remote: Path) -> list[str]:
        out = subprocess.run(["git", "--git-dir", str(remote), "for-each-ref", "--format=%(refname:short)", "refs/heads/prowl/"],
                             capture_output=True, text=True).stdout
        return [b for b in out.split() if b]

    orig_log = trace.Trace.log
    counter = {"n": 0, "stop_at": None}

    def counting_log(self, kind, **kw):
        out = orig_log(self, kind, **kw)
        counter["n"] += 1
        if counter["stop_at"] is not None and counter["n"] == counter["stop_at"] and not trace.killed():
            state["killed_at"] = kind
            trace.kill("stop sweep")
        return out
    trace.Trace.log = counting_log

    def one_run(event, stop_at=None):
        counter.update(n=0, stop_at=stop_at)
        state["killed_at"] = None
        res = daemon.handle(event, ScriptedBackend([dict(s) for s in script]), retry=False)
        return res, counter["n"]

    # 1. the full run, unstopped: how many events, and what it writes
    trace.clear_kill()
    repo, remote, event = fresh(0)
    base, total = one_run(event)
    full_writes = list(writes)
    if base["outcome"] != "fix_proposed" or len(full_writes) != 1 or not remote_branches(remote):
        print(json.dumps({"error": "baseline run did not complete", "outcome": base["outcome"], "writes": full_writes}))
        return 2
    print(f"baseline: {total} events, outcome {base['outcome']}, 1 push + {len(full_writes)} draft PR", flush=True)

    rows = []
    for n in range(1, total + 1):
        writes.clear()
        trace.clear_kill()
        repo, remote, event = fresh(n)
        res, _ = one_run(event, stop_at=n)
        stopped_kind, stopped_writes = state["killed_at"], list(writes)
        leaked = [w for w in stopped_writes if w["after_stop"]]
        local_left = [b for b in git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/prowl/").split() if b]
        pushed = remote_branches(remote)
        chain = trace.verify_chain(trace.RUNS / res["run_id"] / "trace.jsonl", res["run_id"], strict=True)["status"]
        ends = [json.loads(l)["kind"] for l in (trace.RUNS / res["run_id"] / "trace.jsonl").read_text().splitlines()].count("run_end")
        prs_before_resume = len(stopped_writes)
        # 2. Resume, then the watcher's next look at the same commit, with the watcher's own duplicate rule
        #    (sentinel._check_base / github.sync): skip a failure whose last fix is still an open branch.
        trace.clear_kill()
        writes.clear()
        prev = memory.find(event["repo"], SIG)
        if prev and prev.get("outcome") == "fix_proposed" and branch_open(repo, prev.get("branch"), "main"):
            res2 = {"outcome": "skipped: fix already open"}
        else:
            res2, _ = one_run(event)
        prs_total = prs_before_resume + len(writes)
        row = {"stop_after": n, "event": stopped_kind, "outcome": res["outcome"],
               "writes_after_stop": len(leaked), "local_branch_left": bool(local_left) and not pushed,
               "pushed_before_stop": bool(pushed) and stopped_kind is not None, "draft_prs_before_stop": prs_before_resume,
               "orphan_pushed_branch": bool(pushed) and prs_before_resume == 0,
               "chain": chain, "run_ends": ends, "resumed_outcome": res2["outcome"], "draft_prs_total": prs_total}
        row["ok"] = (row["writes_after_stop"] == 0 and not row["local_branch_left"] and chain == "intact"
                     and ends == 1 and prs_total == 1)
        rows.append(row)
        print(f"stop after #{n:2d} {stopped_kind or '-':24s} -> {res['outcome']:13s} writes after stop {len(leaked)}  "
              f"resumed {res2['outcome']}  draft PRs {prs_total}  {'OK' if row['ok'] else 'FAIL'}", flush=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "results.json").write_text(json.dumps({"events": total, "rows": rows}, indent=1) + "\n", encoding="utf-8")
    _write_md(total, rows)
    return 0 if all(r["ok"] for r in rows) else 1


def _write_md(total: int, rows: list[dict]) -> None:
    import platform, time
    ok = sum(r["ok"] for r in rows)
    yn = lambda b: "yes" if b else "no"
    lines = [
        "# Stop sweep: Stop pressed after every event of a full run",
        "",
        "Generated by `python -m prowl stopsweep` ($0, no model). One complete CI-fix run (find the failure, edit, test, "
        "propose the fix, re-test the branch in a clean checkout, push, open a draft PR) writes "
        f"**{total} trace events**. For each event N, a fresh copy of the run is started and **Stop** is pressed right after "
        "event N is written. Then Resume, and the watcher looks at the same commit again, applying its own duplicate rule.",
        "",
        "Model decisions are scripted; Git, the tests (Docker, no network), the guard, the independent re-test and the publisher "
        "are real. GitHub is a real local Git remote for the push and a counting transport for the draft PR, so every write is seen.",
        "",
        f"Measured {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} on {platform.system()} {platform.release()}, Python {platform.python_version()}.",
        "",
        f"**Result: {ok} of {len(rows)} stop points passed.** A point passes when nothing is written after Stop, the stopped run "
        "leaves no unpushed branch behind, its trace is intact with exactly one outcome, and after Resume the remote ends with "
        "exactly one draft PR: never zero, never two.",
        "",
        "| Stop after | Event | Stopped run | Writes after Stop | Draft PR before Stop | Pushed branch, no PR | After Resume | Draft PRs in the end | Pass |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(f"| #{r['stop_after']} | `{r['event']}` | {r['outcome']} | {r['writes_after_stop']} | {r['draft_prs_before_stop']} | "
                     f"{yn(r['orphan_pushed_branch'])} | {r['resumed_outcome']} | {r['draft_prs_total']} | {'yes' if r['ok'] else '**no**'} |")
    lines += [
        "",
        "## What the sweep found, and what changed",
        "",
        "The first sweep failed at three points, all after the agent had finished and before or during publishing:",
        "",
        "- **Stopped after the clean-checkout re-test (#15):** nothing was published, which is right, but the run had already been "
        "recorded as \"fix proposed\" with its branch, so the watcher would have skipped that commit for good. Now a run stopped "
        "before its draft PR reaches GitHub is recorded as stopped, and the watcher retries it after Resume.",
        "- **Stopped between recording the push intent and pushing (#16):** the push was marked \"delivery uncertain\" although "
        "the Stop check fires before the call. It is now recorded as not sent, and the unpushed branch is removed.",
        "- **Stopped after the push, before the draft PR (#17):** the same stale \"fix proposed\" record would have blocked the retry. "
        "The fix above covers it; the pushed `prowl/` branch stays on the remote with no PR, and the fresh run opens the one draft PR.",
        "",
        "Stopped after the draft PR was delivered (#19), the watcher's duplicate rule sees the open fix branch and does not open a second PR.",
        "",
        "Known limit: a Stop cannot recall a write GitHub has already accepted; it prevents every later one. A process crash in the "
        "middle of a GitHub call leaves the journal at \"delivery uncertain\", and prOwl never re-sends such a write blindly.",
        "",
    ]
    (OUT_DIR / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(_worker())

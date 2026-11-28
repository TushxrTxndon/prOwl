"""The unattended loop: sentinel + inbox -> agent -> independent verification -> memory -> digest."""
import json
import threading
import time
import uuid
from pathlib import Path

from . import agent, github, memory
from .sentinel import Sentinel, verify_branch
from .tools import OUTBOX
from .trace import HOME, ROOT, Trace, clear_kill, kill, killed

INBOX = HOME / "inbox"
EVENT_TYPES = {"ci_failure", "pull_request", "issue"}
MAX_ATTEMPTS = 3


def validate(event: dict) -> None:
    if event.get("type") not in EVENT_TYPES:
        raise ValueError(f"type must be one of {sorted(EVENT_TYPES)}")
    if not (ROOT / str(event.get("repo", ""))).is_dir():
        raise ValueError(f"repo not found: {event.get('repo')} (run `python -m prowl setup-demo` first?)")
    if "body" not in event and not (ROOT / str(event.get("body_file", ""))).is_file():
        raise ValueError("event needs `body` or an existing `body_file`")


def enqueue(event: dict, tag: str = "") -> None:
    """Events are written to disk before anything runs, so a crash or a stop never loses one."""
    INBOX.mkdir(exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}-{event['type']}{tag}.json"
    (INBOX / name).write_text(json.dumps(event), encoding="utf-8")


def requeue(event: dict, delay_s: int, count: bool = True) -> None:
    attempt = event.get("attempt", 1) + (1 if count else 0)
    enqueue({**event, "attempt": attempt, "not_before": time.time() + delay_s}, f"-retry{attempt}")


def handle(event: dict, backend=None, retry: bool = True) -> dict:
    """Run one event end to end. Returns the run result plus what was recorded about it."""
    res = agent.run(event, backend)
    entry = {"title": event.get("title"), "type": event["type"], "signature": event.get("signature"),
             "run_id": res["run_id"], "outcome": res["outcome"], "cost": res["cost_usd"]}
    if res.get("branch"):
        # trust but verify: re-run the suite on the committed branch in a clean checkout.
        # A PR fixup is held to "no new failures" against the PR's own commit, which may already fail.
        baseline = event.get("ref") if event["type"] == "pull_request" else None
        ok, tail = verify_branch(ROOT / event["repo"], res["branch"], baseline)
        entry.update(branch=res["branch"], verified=ok)
        t = Trace(res["run_id"])
        t.step, t.cost = res["steps"], res["cost_usd"]
        t.log("independent_verification", branch=res["branch"], passed=ok, output=tail[-600:])
        if ok is False:  # None: the kill switch stopped the re-test; that is not a failure
            (OUTBOX / res["run_id"] / "verification_failed.md").write_text(
                f"# Fix branch {res['branch']} failed independent verification\n\nDo not merge.\n\n```\n{tail}\n```\n",
                encoding="utf-8")
    if res["outcome"] == "backend_error" and res.get("retryable") and retry:
        if res.get("fatal_backend"):  # our setup is broken (key, balance): the event keeps all its attempts
            requeue(event, delay_s=0, count=False)
        else:
            requeue(event, delay_s=60 * event.get("attempt", 1))
    else:
        memory.record(event["repo"], **entry)
        if event.get("github"):
            try:
                acts = github.publish(event, {**res, **entry})
                entry["github"] = [a.get("status") for a in acts]
            except Exception as e:  # posting results must never take the watcher down
                Trace(res["run_id"]).log("github_publish", what="publish", status=f"failed: {type(e).__name__}: {e}"[:300])
    memory.digest()
    return {**res, **entry}


def due_inbox_events() -> list[tuple[Path, dict]]:
    out, rejected = [], INBOX / "rejected"
    for f in sorted(INBOX.glob("*.json")):
        try:
            event = json.loads(f.read_text(encoding="utf-8"))
            validate(event)
        except (ValueError, json.JSONDecodeError) as e:
            rejected.mkdir(parents=True, exist_ok=True)
            print(f"rejected {f.name}: {e}", flush=True)
            f.rename(rejected / f.name)
            continue
        if event.get("not_before", 0) <= time.time():
            out.append((f, event))
    return out


def watch(repos: list[str], port: int | None, poll_s: float = 5.0, github_slugs: list[str] | None = None) -> None:
    from .dashboard import serve

    clear_kill()  # starting the watcher is an explicit human decision to resume
    if port:
        serve(port)
    INBOX.mkdir(exist_ok=True)
    done = INBOX / "done"
    done.mkdir(exist_ok=True)
    hub = github.GitHubWatcher(github_slugs) if github_slugs else None
    repos = repos + (hub.repos if hub else [])
    sentinel = Sentinel(repos) if repos else None
    print(f"watching {', '.join(repos) or 'no repos'} + inbox/ (Ctrl+C or the KILL button stops everything)", flush=True)
    if hub:
        print("GitHub: " + ("PUBLISHING results (reviews, draft PRs, issue comments)" if github.publishing()
                            else "dry run, results are written to outbox/<run>/github.md only (add --publish to post)"), flush=True)
    try:
        def beat():  # lets the monitor show whether the watcher is on duty, even during a long run
            while not killed():
                (HOME / "runs" / "watcher.json").write_text(json.dumps({"t": time.time(), "repos": repos}), encoding="utf-8")
                time.sleep(5)

        threading.Thread(target=beat, daemon=True).start()
        while not killed():
            for event in hub.poll() if hub else []:  # first, so PR branches are mirrored before the sentinel looks
                enqueue(event)
            for event in sentinel.poll() if sentinel else []:
                enqueue(event)
            for path, event in due_inbox_events():
                if killed():
                    break
                path.rename(done / path.name)  # claim before running, so a crash never re-runs it
                res = handle(event)
                print(json.dumps({k: res.get(k) for k in ("run_id", "outcome", "cost_usd", "branch", "verified")}), flush=True)
                if res.get("fatal_backend"):
                    print(f"backend unusable ({res.get('error')}). Event re-queued; fix .env and start watch again.", flush=True)
                    return
            for _ in range(int(poll_s / 0.2)):
                if killed():
                    break
                time.sleep(0.2)
    except KeyboardInterrupt:
        kill("ctrl-c")
    print("kill switch engaged: watcher stopped. Start `watch` again to resume.", flush=True)

"""The unattended loop: sentinel + inbox -> agent -> independent verification -> memory -> digest."""
import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlparse

from . import agent, github, guard, memory
from .sentinel import Sentinel, verify_branch
from .tools import GIT, OUTBOX
from .trace import HOME, ROOT, Cancelled, Trace, _atomic_write, _file_lock, assert_live, epoch, is_live, kill, killed, resume_kill_state

INBOX = HOME / "inbox"
IN_PROGRESS = INBOX / "in_progress"
EVENT_TYPES = {"ci_failure", "pull_request", "issue"}
PRIORITY = {"ci_failure": 0, "pull_request": 1, "issue": 2}
MAX_ATTEMPTS = 3


def validate(event: dict, watched_repos: list[str] | None = None) -> None:
    if not isinstance(event, dict):
        raise ValueError("event must be a JSON object")
    kind = event.get("type")
    if not isinstance(kind, str) or kind not in EVENT_TYPES:
        raise ValueError(f"type must be one of {sorted(EVENT_TYPES)}")
    if not isinstance(event.get("title", ""), str):
        raise ValueError("title must be text")
    if event.get("body") is not None and not isinstance(event["body"], str):
        raise ValueError("body must be text")
    due = event.get("not_before", 0)
    if type(due) not in (int, float) or not math.isfinite(due):
        raise ValueError("not_before must be a finite timestamp")
    raw_repo = str(event.get("repo", ""))
    if not raw_repo.strip():
        raise ValueError("repo is required")
    if ".." in Path(raw_repo).parts:
        raise ValueError(f"repo path traversal not allowed: {raw_repo}")
    repo_path = (ROOT / raw_repo).resolve()
    root_res, tmp_res, home_res = ROOT.resolve(), Path(tempfile.gettempdir()).resolve(), HOME.resolve()
    allowed = (
        repo_path == root_res
        or root_res in repo_path.parents
        or tmp_res in repo_path.parents
        or home_res in repo_path.parents
        or any(repo_path == (ROOT / repo).resolve() for repo in watched_repos or [])
    )
    if not allowed:
        raise ValueError(f"repo outside allowed root: {raw_repo}")
    if not repo_path.is_dir():
        raise ValueError(f"repo not found: {event.get('repo')} (run `python -m prowl setup-demo` first?)")
    if event.get("body") is None:
        raw_bf = str(event.get("body_file", ""))
        if not raw_bf.strip() or ".." in Path(raw_bf).parts or Path(raw_bf).is_absolute():
            raise ValueError(f"body_file path traversal not allowed: {raw_bf}")
        bf_path = (ROOT / raw_bf).resolve()
        if root_res not in bf_path.parents or not bf_path.is_file():
            raise ValueError("event needs `body` or an existing `body_file` inside root")


def enqueue(event: dict, tag: str = "") -> None:
    """Events are written to disk before anything runs, so a crash or a stop never loses one."""
    INBOX.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}-{event['type']}{tag}.json"
    _atomic_write(INBOX / name, json.dumps(event))


def enqueue_detected(event: dict) -> None:
    """Persist one inbox item per observed revision, even if discovery repeats after a crash."""
    meta = event.get("github") or {}
    # a failing commit is one case, whether repo watch or GitHub Actions noticed it first
    source = None if event["type"] == "ci_failure" else event["source"]
    key = [event["type"], event["repo"], source, event.get("ref"), event.get("base"), meta.get("base_ref")]
    event_id = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]
    name = f"detected-{event_id}-{event['type']}.json"
    with _file_lock(INBOX / ".discovery.lock"):
        if any((folder / name).exists() for folder in (INBOX, INBOX / "in_progress", INBOX / "done")):
            return
        _atomic_write(INBOX / name, json.dumps(event))


def requeue(event: dict, delay_s: int, count: bool = True) -> None:
    attempt = event.get("attempt", 1) + (1 if count else 0)
    enqueue({**event, "attempt": attempt, "not_before": time.time() + delay_s}, f"-retry{attempt}")


def recover_in_progress() -> int:
    in_prog = INBOX / "in_progress"
    if not in_prog.exists():
        return 0
    count = 0
    for f in sorted(in_prog.glob("*.json")):
        f.replace(INBOX / f.name)
        count += 1
    return count


def _notify_webhook(event: dict, res: dict) -> None:
    url = os.getenv("PROWL_NOTIFY_WEBHOOK", "").strip()
    if not url.startswith("https://") or not urlparse(url).hostname:
        return
    untrusted = str(event.get("body", ""))
    title, _ = guard.redact_echoes(str(event.get("title", ""))[:140], untrusted)
    text, _ = guard.scrub_text(
        f"[prOwl] {event['type']} ({event['repo']}): {title} -> {res.get('outcome')} "
        f"(run {res.get('run_id')}, ${res.get('cost_usd', 0):.3f})",
        untrusted,
    )
    raw = json.dumps({"text": text})
    guard.check_outbound(raw)
    req = urllib.request.Request(url, data=raw.encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        Trace(res["run_id"]).log("webhook_error", error=f"{type(e).__name__}: {e}"[:300])


def _settle_stopped_publish(event: dict, res: dict, entry: dict) -> None:
    """Stop landed while publishing. If the draft PR never reached GitHub, record the run as stopped so the
    watcher retries the commit (a "fix proposed" entry would make it skip the commit as already handled),
    and remove the fix branch if it was never pushed either. A delivered or uncertain write is left alone."""
    try:
        acts = json.loads((OUTBOX / res["run_id"] / "github.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        acts = []
    sent = lambda a: a.get("status") == "done" or a.get("delivery") == "unknown"
    if any(sent(a) for a in acts if a.get("do") != "push"):
        return
    if res.get("branch") and not any(sent(a) for a in acts if a.get("do") == "push"):
        subprocess.run([*GIT, "-C", str(ROOT / event["repo"]), "branch", "-D", res["branch"]], capture_output=True)
        res["branch"], entry["branch"] = None, None
    res["outcome"] = entry["outcome"] = "killed"
    entry["publish_cancelled"] = True
    memory.record(event["repo"], **entry)


def handle(event: dict, backend=None, retry: bool = True, save_publication=None, *, run_epoch: int | None = None,
           resume_verified_drafts: bool = False) -> dict:
    """Run one event end to end. Returns the run result plus what was recorded about it."""
    if run_epoch is None:
        current = epoch()
        res = agent.run(event, backend)
        run_epoch = res.get("run_epoch", current)
    else:
        res = agent.run(event, backend, run_epoch=run_epoch)
    entry = {"title": event.get("title"), "type": event["type"], "signature": event.get("signature"),
             "run_id": res["run_id"], "outcome": res["outcome"], "cost": res["cost_usd"]}
    if res.get("branch"):
        if res["outcome"] == "killed" or not is_live(run_epoch):
            subprocess.run([*GIT, "-C", str(ROOT / event["repo"]), "branch", "-D", res["branch"]], capture_output=True)
            res["branch"], entry["branch"] = None, None
        else:
            # trust but verify: re-run the suite on the committed branch in a clean checkout.
            # A PR fixup is held to "no new failures" against the PR's own commit, which may already fail.
            baseline = event.get("ref") if event["type"] == "pull_request" else None
            verify_options = {"require_docker": True, "trusted_ref": event.get("base") or event.get("ref"),
                              "run_epoch": run_epoch} if event.get("github") else {}
            pinned_commit = None
            if (resume_verified_drafts and event.get("github") and event["type"] == "ci_failure"
                    and res["outcome"] == "fix_proposed" and github.publishing() and not github.requires_approval()):
                try:
                    guard.check_branch(res["branch"])
                    commit = github._git(ROOT / event["repo"], "rev-parse", "--verify",
                                         f"refs/heads/{res['branch']}", run_epoch=run_epoch)
                    if github.COMMIT_SHA.fullmatch(commit):
                        pinned_commit = commit
                except (guard.Blocked, OSError, subprocess.SubprocessError, Cancelled):
                    pass  # normal verification still applies, with no restart permission recorded
            ok, tail = verify_branch(ROOT / event["repo"], pinned_commit or res["branch"], baseline, **verify_options)
            entry.update(branch=res["branch"], verified=ok)
            if ok is True and pinned_commit is not None:
                entry["recovery_commit"] = pinned_commit
            t = Trace(res["run_id"])
            t.step, t.cost = res["steps"], res["cost_usd"]
            t.log("independent_verification", branch=res["branch"], passed=ok, output=tail[-600:])
            if ok is False:  # None: the kill switch stopped the re-test; that is not a failure
                try:
                    clean_tail, _ = guard.scrub_text(tail[-8000:], event.get("body", ""))
                except guard.Blocked:
                    clean_tail = "[redacted: verification log contained credential-like text]"
                _atomic_write(
                    OUTBOX / res["run_id"] / "verification_failed.md",
                    f"# Fix branch {res['branch']} failed independent verification\n\nDo not merge.\n\n```\n{clean_tail}\n```\n",
                )
    if event.get("preview"):
        return {**res, **entry}
    if res["outcome"] == "backend_error" and res.get("retryable") and retry:
        if res.get("fatal_backend"):  # our setup is broken (key, balance): the event keeps all its attempts
            requeue(event, delay_s=0, count=False)
        else:
            requeue(event, delay_s=60 * event.get("attempt", 1))
    else:
        memory.record(event["repo"], **entry)
        if event.get("github") and res["outcome"] != "killed" and not is_live(run_epoch):
            _settle_stopped_publish(event, res, entry)  # stopped after verification, before anything was published
        if event.get("github") and res["outcome"] != "killed" and is_live(run_epoch):
            publication = {**res, **entry}
            if save_publication is not None:
                save_publication(publication)
            try:
                assert_live(run_epoch, "github publish")
                acts = github.publish(event, publication, run_epoch=run_epoch)
                entry["github"] = [a.get("status") for a in acts]
            except Cancelled as e:
                Trace(res["run_id"]).log("cancelled", tool="github_publish", reason=str(e), code=e.code)
                res["outcome"] = "killed"
                entry["outcome"] = "killed"
                entry["publish_cancelled"] = True
                if not is_live(run_epoch):
                    _settle_stopped_publish(event, res, entry)
            except Exception as e:  # posting results must never take the watcher down
                Trace(res["run_id"]).log("github_publish", what="publish", status=f"failed: {type(e).__name__}: {e}"[:300])
            if not is_live(run_epoch):
                _settle_stopped_publish(event, res, entry)
        if res["outcome"] != "killed" and is_live(run_epoch):
            try:
                _notify_webhook(event, {**res, **entry})
            except guard.Blocked as e:
                Trace(res["run_id"]).log("guard_block", tool="notify_webhook", reason=str(e))
            except Exception as e:
                Trace(res["run_id"]).log("webhook_error", error=f"{type(e).__name__}: {e}"[:300])
    memory.digest()
    return {**res, **entry}


def handle_claimed_event(event: dict, checkpoint: Path, *, resume_verified_drafts: bool = False,
                         restart_epoch: int | None = None) -> dict:
    if checkpoint.exists():
        res = json.loads(checkpoint.read_text(encoding="utf-8"))
        current_epoch = epoch()
        original_epoch = res.get("run_epoch")
        commit = res.get("recovery_commit")
        resume = (resume_verified_drafts and restart_epoch == current_epoch
                  and type(original_epoch) is int and current_epoch == original_epoch + 1
                  and event["type"] == "ci_failure" and res["outcome"] == "fix_proposed"
                  and res.get("verified") is True and isinstance(commit, str) and github.COMMIT_SHA.fullmatch(commit)
                  and github.publishing() and not github.requires_approval() and is_live(current_epoch))
        acts = github.publish(event, res, live=bool(resume), run_epoch=current_epoch,
                              recovery_commit=commit if resume else None)
        Trace(res["run_id"]).log("publication_recovered", statuses=[a.get("status") for a in acts],
                                 unattended=bool(resume))
        return {**res, "github": [a.get("status") for a in acts]}
    return handle(event, save_publication=lambda res: _atomic_write(checkpoint, json.dumps(res)),
                  resume_verified_drafts=resume_verified_drafts)


def due_inbox_events(watched_repos: list[str] | None = None) -> list[tuple[Path, dict]]:
    out, rejected = [], INBOX / "rejected"
    if not INBOX.exists():
        return []
    for f in sorted(INBOX.glob("*.json")):
        try:
            event = json.loads(f.read_text(encoding="utf-8"))
            validate(event, watched_repos)
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as e:
            rejected.mkdir(parents=True, exist_ok=True)
            print(f"rejected {f.name}: {e}", flush=True)
            f.replace(rejected / f.name)
            continue
        if event.get("not_before", 0) <= time.time():
            out.append((f, event))
    out.sort(key=lambda pair: (PRIORITY.get(pair[1].get("type"), 9), pair[1].get("not_before", 0), pair[0].name))
    return out


def watch(repos: list[str], port: int | None, poll_s: float = 5.0, github_slugs: list[str] | None = None,
          pr_only: bool = False, resume_verified_drafts: bool = False) -> None:
    from .dashboard import serve

    start_epoch, was_stopped = resume_kill_state()  # explicit startup may resume a paused watcher
    restart_epoch = None if was_stopped else start_epoch
    recovery_targets = {slug.casefold() for slug in github_slugs or []} if resume_verified_drafts else set()
    if port:
        serve(port)
    INBOX.mkdir(parents=True, exist_ok=True)
    in_prog, done = INBOX / "in_progress", INBOX / "done"
    in_prog.mkdir(exist_ok=True)
    done.mkdir(exist_ok=True)
    recover_in_progress()
    hub = github.GitHubWatcher(github_slugs, pr_only=pr_only, deliver=enqueue_detected) if github_slugs else None
    repos = repos + (hub.repos if hub else [])
    sentinel = Sentinel(repos, pr_only=pr_only, deliver=enqueue_detected) if repos else None
    print(f"watching {', '.join(repos) or 'no repos'} + inbox/ (Ctrl+C or Stop everything)", flush=True)
    if hub:
        mode = ("dry run. GitHub actions are saved to the outbox." if not github.publishing() else
                "approval required. Review staged actions in the monitor." if github.requires_approval() else
                "auto-publish. Results are sent to GitHub.")
        print(f"GitHub: {mode}", flush=True)
    stop_hb = threading.Event()
    hb_path = HOME / "runs" / "watcher.json"

    def write_hb(paused: bool | None = None) -> None:
        try:
            _atomic_write(hb_path, json.dumps({"t": time.time(), "repos": repos, "paused": killed() if paused is None else paused}))
        except OSError:  # best effort: a reader or a virus scan holding the file must never stop the watcher; the next beat retries
            pass

    def beat():  # lets the monitor show whether the watcher is on duty, even during a long run
        while not stop_hb.is_set():
            write_hb()
            stop_hb.wait(5)

    threading.Thread(target=beat, daemon=True).start()
    try:
        while True:
            if killed():
                if not port:
                    break
                write_hb(True)
                while killed():
                    time.sleep(0.01)
                write_hb(False)
                print("resumed by monitor", flush=True)
            if hub:  # mirror PR branches before the sentinel looks
                hub.poll()
            if sentinel:
                sentinel.poll()
            due = due_inbox_events(repos)
            if pr_only:
                due = [(path, event) for path, event in due if event["type"] == "pull_request"]
            if due:
                path, event = due[0]
                if not killed():
                    claimed = in_prog / path.name  # claim in_progress first; crash leaves it recoverable
                    try:
                        path.replace(claimed)
                    except FileNotFoundError:
                        continue
                    checkpoint = INBOX / "publication" / path.name
                    meta = event.get("github")
                    recover_draft = isinstance(meta, dict) and str(meta.get("slug", "")).casefold() in recovery_targets
                    res = handle_claimed_event(event, checkpoint, resume_verified_drafts=recover_draft,
                                               restart_epoch=restart_epoch)
                    if claimed.exists():
                        claimed.replace(path if res.get("outcome") == "killed" else done / claimed.name)
                    if not res.get("publish_cancelled"):
                        checkpoint.unlink(missing_ok=True)
                    print(json.dumps({k: res.get(k) for k in ("run_id", "outcome", "cost_usd", "branch", "verified")}), flush=True)
                    if res.get("fatal_backend"):
                        print(f"backend unusable ({res.get('error')}). Event re-queued; fix .env and start watch again.", flush=True)
                        return
                continue
            for _ in range(max(1, int(poll_s / 0.01))):
                if killed():
                    break
                time.sleep(0.01)
    except KeyboardInterrupt:
        kill("ctrl-c")
    finally:
        stop_hb.set()
    print("kill switch engaged: watcher stopped. Start `watch` again to resume.", flush=True)

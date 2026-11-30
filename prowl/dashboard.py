"""Live monitor: the workflow as a signal-box line, every run's steps, results, the kill switch,
HITL GitHub approval, pause/resume, and a form to hand the agent an issue. Local only (127.0.0.1)."""
from functools import lru_cache
import hmac
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import github, guard
from .presentation import review_overview
from .tools import OUTBOX
from .trace import ROOT, RUNS, Cancelled, clear_kill, epoch, is_live, kill, killed, stop_reason, verify_chain, verify_trace  # noqa: F401 (ROOT is patched in tests)

PAGE = Path(__file__).parent / "static" / "monitor.html"
PAGES = {"/": PAGE, "/index.html": PAGE, "/walkthrough": PAGE.with_name("walkthrough.html")}
WEB_ASSETS = {"workspace.css": "text/css", **{name: "text/javascript" for name in (
    "refresh.js", "review-overview.js", "monitor.js", "walkthrough.js",
)}}
WEB_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
              "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'")
HEARTBEAT = RUNS / "watcher.json"
RUN_ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,127}$")
_FALLBACK_TOKEN = secrets.token_urlsafe(24)


def _safe_run_dir(run_id: str) -> Path | None:
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id) or ".." in run_id or run_id in (".", ".."):
        return None
    runs_root, out_root = RUNS.resolve(), OUTBOX.resolve()
    raw_rdir, raw_odir = RUNS / run_id, OUTBOX / run_id
    if raw_rdir.is_symlink() or raw_odir.is_symlink() or (raw_rdir / "trace.jsonl").is_symlink():
        return None
    rdir, odir = raw_rdir.resolve(), raw_odir.resolve()
    if rdir.parent != runs_root or odir.parent != out_root or not rdir.is_dir():
        return None
    return rdir


def _read(run_id: str) -> list[dict]:
    path = RUNS / run_id / "trace.jsonl"
    if path.is_symlink() or not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
            if isinstance(record, dict):
                out.append(record)
        except ValueError:
            pass  # a line being written right now
    return out


def summarize(run_id: str, recs: list[dict]) -> dict:
    first = lambda kind: next((r for r in recs if r.get("kind") == kind), None)
    start, end, ver = first("run_start") or {}, first("run_end"), first("independent_verification")
    last = recs[-1] if recs else {}
    ev = start.get("event", {})
    repo = ev.get("github", {}).get("slug") if ev.get("preview") else ev.get("repo")
    return {
        "id": run_id, "title": ev.get("title") or run_id.split("-", 3)[-1].replace("-", " ").capitalize(), "type": ev.get("type"), "source": ev.get("source"),
        "repo": repo, "backend": start.get("backend"), "model": start.get("model"),
        **({"preview": True} if ev.get("preview") else {}),
        **({"checks_only": True} if ev.get("checks_only") else {}),
        "started": start.get("t"), "max_steps": start.get("max_steps"), "max_cost": start.get("max_cost_usd"),
        "state": (end.get("outcome") or "incomplete") if end else "running",
        "step": last.get("step", 0), "cost_usd": last.get("cost_usd", 0),
        "branch": (end or {}).get("branch"), "verified": ver["passed"] if ver else None,
        "blocks": sum(r.get("kind") == "guard_block" for r in recs), "tools": sum(r.get("kind") == "tool_call" for r in recs),
        "last_kind": last.get("kind"), "last_tool": last.get("tool"),
    }


def _revision(path: Path) -> tuple[int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=128)
def _summary(path: Path, revision: tuple) -> dict:
    return summarize(path.parent.name, _read(path.parent.name))


@lru_cache(maxsize=2)
def _recent_activity(path: Path, revision: tuple) -> list[dict]:
    return [r for r in _read(path.parent.name) if r.get("kind") != "run_start"][-12:]


@lru_cache(maxsize=128)
def _publication(path: Path, revision: tuple) -> list[dict]:
    if path.is_symlink():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) and all(isinstance(row, dict) for row in data) else []


def delivery_state(actions: list[dict]) -> str | None:
    """One state for the operator inbox and the approval response."""
    if not actions:
        return None
    if any(action.get("delivery") == "unknown" for action in actions):
        return "unknown"
    if any(action.get("delivery") == "sending" for action in actions):
        return "sending"
    if all(action.get("status") == "done" for action in actions):
        return "published"
    if any(str(action.get("status", "")).startswith(("skipped:", "failed:", "cancelled:")) for action in actions):
        return "blocked"
    if any(action.get("status") == "dry-run" for action in actions):
        return "staged"
    return None


def _runs() -> list[dict]:
    runs = []
    for path in sorted((p for p in RUNS.glob("*/trace.jsonl") if not p.parent.name.startswith("_")), reverse=True):
        try:
            revision = _revision(path)
            summary = _summary(path, revision)
            receipt = OUTBOX / path.parent.name / "github.json"
            publication = _revision(receipt) if receipt.is_file() else ()
        except FileNotFoundError:
            continue
        actions = _publication(receipt, publication) if publication else []
        runs.append({**summary, "revision": ":".join(map(str, revision + publication)),
                     "delivery": delivery_state(actions)})
        if len(runs) == 60:
            break
    return runs


def _watcher() -> dict:
    try:
        hb = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"alive": False, "repos": [], "paused": False}
    return {"alive": time.time() - hb.get("t", 0) < 20, "repos": hb.get("repos", []), "paused": bool(hb.get("paused"))}


def _allowed_repos() -> list[str]:
    return list(_watcher().get("repos") or [])


def _pending() -> list[dict]:
    from .daemon import INBOX
    out = []
    for folder, active in ((INBOX / "in_progress", True), (INBOX, False)):
        if not folder.exists():
            continue
        for f in sorted(folder.glob("*.json")):
            try:
                e = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"type": e.get("type"), "title": e.get("title"), "attempt": e.get("attempt", 1),
                        "waits_until": e.get("not_before"), "active": active})
    return out


def state() -> dict:
    activity = []
    for name in ("_sentinel", "_github"):
        try:
            path = RUNS / name / "trace.jsonl"
            activity.extend(_recent_activity(path, _revision(path)))
        except FileNotFoundError:
            pass
    sentinel = sorted(activity, key=lambda row: row.get("t", ""))[-12:]
    w = _watcher()
    return {"killed": killed(), "stop_reason": stop_reason() if killed() else None, "epoch": epoch(),
            "paused": bool(w.get("paused")), "publishing": github.publishing(),
            "approval_required": github.requires_approval(), "allowed_repos": _allowed_repos(),
            "watcher": w, "runs": _runs(), "pending": _pending(), "sentinel": sentinel,
            "server_day": time.strftime("%Y%m%d"), "now": time.time()}


def run_detail(run_id: str) -> dict:
    recs = _read(run_id)
    box = OUTBOX / run_id
    # .json files are the machine-readable twins of the .md ones (for the GitHub adapter); people read the .md
    files = {f.name: f.read_text(encoding="utf-8", errors="replace")[:100_000]
             for f in sorted(box.glob("*")) if f.is_file() and not f.is_symlink() and f.suffix != ".json"} if box.exists() else {}
    gh_json = box / "github.json"
    try:
        gh_actions = _publication(gh_json, _revision(gh_json))
    except FileNotFoundError:
        gh_actions = []
    path = RUNS / run_id / "trace.jsonl"
    chain = verify_chain(path, run_id) if path.exists() else None
    return {"summary": summarize(run_id, recs), "records": recs, "outbox": files,
            "github_actions": gh_actions, "delivery": delivery_state(gh_actions),
            "publishing": github.publishing(), "chain": chain,
            "review_overview": review_overview(box, recs)}


def hand_over_issue(data: dict) -> dict:
    """Write an issue into the inbox, exactly as a webhook would. Validated: this is a trust boundary."""
    from .daemon import enqueue
    title, body = str(data.get("title", "")).strip(), str(data.get("body", "")).strip()
    if not 3 <= len(title) <= 200:
        raise ValueError("Give the issue a title of 3 to 200 characters.")
    if not 10 <= len(body) <= 20_000:
        raise ValueError("Describe the issue in 10 to 20,000 characters.")
    allowed = _allowed_repos()
    if not allowed:
        raise ValueError("No repo to file it against. Run `python -m prowl setup-demo` first.")
    raw_repo = data.get("repo")
    repo = str(raw_repo).strip() if raw_repo is not None else ""
    if not repo:
        repo = allowed[0]
    if repo not in allowed:
        raise ValueError("Selected repo is not in watched repos allowlist.")
    enqueue({"type": "issue", "repo": repo, "title": f"Issue: {title}", "source": "monitor", "body": body})
    return {"queued": True, "repo": repo, "watcher": _watcher()["alive"]}


def approve_publish(run_id: str) -> dict:
    """Execute staged dry-run GitHub actions for a finished run after human approval in the UI."""
    run_epoch = epoch()
    if not github.publishing():
        raise PermissionError("publishing is disabled (start with --publish or PROWL_GITHUB_PUBLISH=1)")
    if not is_live(run_epoch):
        raise PermissionError("kill switch is active; resume before publishing")
    if not _safe_run_dir(run_id):
        raise ValueError("invalid run_id")
    gh_json = OUTBOX / run_id / "github.json"
    if not gh_json.is_file() or gh_json.is_symlink():
        raise ValueError("no staged GitHub actions for this run")
    staged = json.loads(gh_json.read_text(encoding="utf-8"))
    if not isinstance(staged, list) or not all(isinstance(a, dict) for a in staged):
        raise ValueError("invalid staged GitHub actions")
    delivery = delivery_state(staged)
    if delivery == "sending":
        raise ValueError("A GitHub write is in progress or was interrupted. Check GitHub before retrying.")
    if delivery == "unknown":
        raise ValueError("A previous GitHub write may have succeeded. Check its remote result before trying again.")
    if not any(a.get("status") == "dry-run" for a in staged):
        raise ValueError("no pending dry-run GitHub actions for this run")
    try:
        snapshot = (RUNS / run_id / "trace.jsonl").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise PermissionError("The run trace could not be read.") from None
    if not verify_trace(snapshot, run_id, strict=True)["ok"]:
        raise PermissionError("Approval requires a valid trace signed by this installation.")
    recs = [json.loads(line) for line in snapshot.splitlines() if line.strip()]
    start = next((r for r in recs if r.get("kind") == "run_start"), {})
    end = next((r for r in recs if r.get("kind") == "run_end"), {})
    ver = next((r for r in recs if r.get("kind") == "independent_verification"), None)
    event = start.get("event") or {}
    if not event.get("github") or end.get("outcome") in (None, "killed", "backend_error", "error"):
        raise ValueError("run is not eligible for publishing")
    slug = event["github"]["slug"]
    for act in staged:
        if act.get("do") == "push":
            guard.check_branch(act.get("branch", ""))
        else:
            guard.check_github_call(slug, act.get("path", ""), act.get("payload") or {})
    res = {"run_id": run_id, "outcome": end.get("outcome"), "branch": end.get("branch"),
           "verified": ver.get("passed") if ver else None, "steps": end.get("steps", 0),
           "cost_usd": end.get("total_cost_usd", 0)}
    try:
        acts = github.publish(event, res, live=True, run_epoch=run_epoch, approved=staged)
    except Cancelled as e:
        raise PermissionError(str(e))
    except github.ApprovalChanged as e:
        raise ValueError(str(e)) from e
    except github.GitHubError:
        raise ValueError("Could not prepare publication. Check the run’s GitHub actions.") from None
    delivery = delivery_state(acts)
    return {"ok": delivery == "published", "delivery": delivery, "actions": acts}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/json", code=200):
        data = body.encode() if isinstance(body, str) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", WEB_POLICY + "; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def _valid_host(self) -> bool:
        port = self.server.server_address[1]
        return (self.headers.get("Host") or "").lower() in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _same_origin(self) -> bool:
        # another website open in the browser must not be able to stop the agent, publish, or file issues
        origin = self.headers.get("Origin")
        port = self.server.server_address[1]
        return origin is None or origin.lower() in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _valid_token(self) -> bool:
        expected = getattr(self.server, "csrf_token", _FALLBACK_TOKEN)
        got = self.headers.get("X-Prowl-Token") or ""
        return bool(expected) and hmac.compare_digest(got.encode("utf-8"), expected.encode("ascii"))

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise ValueError("invalid Content-Length")
        if n < 0:
            raise ValueError("negative Content-Length")
        if n > 64_000:
            raise OverflowError("too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if not self._valid_host():
            return self._send({"error": "invalid Host header"}, code=403)
        parsed = urlparse(self.path)
        route = parsed.path
        asset = route[1:]
        if asset in WEB_ASSETS:
            return self._send(PAGE.with_name(asset).read_text(encoding="utf-8"), WEB_ASSETS[asset] + "; charset=utf-8")
        if route in PAGES:
            tok = getattr(self.server, "csrf_token", _FALLBACK_TOKEN)
            html = PAGES[route].read_text(encoding="utf-8").replace(
                '<meta name="prowl-token" content="">', f'<meta name="prowl-token" content="{tok}">', 1
            )
            return self._send(html, "text/html; charset=utf-8")
        if route == "/api/state":
            return self._send(state())
        if route == "/api/run":
            run_id = (parse_qs(parsed.query).get("id") or [""])[0]
            if _safe_run_dir(run_id):
                return self._send(run_detail(run_id))
        self._send({"error": "not found"}, code=404)

    def do_POST(self):
        if not self._valid_host() or not self._same_origin() or not self._valid_token():
            return self._send({"error": "cross-origin or missing token refused"}, code=403)
        if self.path == "/api/kill":
            kill("monitor button")
            return self._send({"killed": True, "epoch": epoch()})
        if self.path == "/api/resume":
            return self._send({"killed": False, "epoch": clear_kill()})
        if self.path in ("/api/issue", "/api/approve"):
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                return self._send({"error": "send JSON"}, code=415)
            try:
                body = self._read_json()
                if not isinstance(body, dict):
                    raise ValueError("send a JSON object")
                if self.path == "/api/issue":
                    return self._send(hand_over_issue(body))
                return self._send(approve_publish(str(body.get("run_id", ""))))
            except OverflowError as e:
                return self._send({"error": str(e)}, code=413)
            except PermissionError as e:
                return self._send({"error": str(e)}, code=403)
            except (ValueError, json.JSONDecodeError, guard.Blocked) as e:
                return self._send({"error": str(e)}, code=400)
        self._send({"error": "not found"}, code=404)


def serve(port: int = 8765, background: bool = True):
    RUNS.mkdir(exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.csrf_token = secrets.token_urlsafe(24)
    print(f"monitor: http://127.0.0.1:{server.server_address[1]}", flush=True)
    print(f"walkthrough (start here): http://127.0.0.1:{server.server_address[1]}/walkthrough", flush=True)
    if background:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    else:
        server.serve_forever()
    return server

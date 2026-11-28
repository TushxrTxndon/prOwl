"""Live monitor: the workflow as a signal-box line, every run's steps, results, the kill switch,
and a form to hand the agent an issue. Local only (127.0.0.1)."""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .tools import OUTBOX
from .trace import ROOT, RUNS, STOP_FILE, kill, killed, verify_chain

PAGE = Path(__file__).parent / "static" / "monitor.html"
HEARTBEAT = RUNS / "watcher.json"
RUN_ID = re.compile(r"[\w.\-]+")


def _read(run_id: str) -> list[dict]:
    path = RUNS / run_id / "trace.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass  # a line being written right now
    return out


def summarize(run_id: str, recs: list[dict]) -> dict:
    first = lambda kind: next((r for r in recs if r["kind"] == kind), None)
    start, end, ver = first("run_start") or {}, first("run_end"), first("independent_verification")
    last = recs[-1] if recs else {}
    ev = start.get("event", {})
    return {
        "id": run_id, "title": ev.get("title") or run_id.split("-", 3)[-1].replace("-", " ").capitalize(), "type": ev.get("type"), "source": ev.get("source"),
        "repo": ev.get("repo"), "backend": start.get("backend"), "model": start.get("model"),
        "started": start.get("t"), "max_steps": start.get("max_steps"), "max_cost": start.get("max_cost_usd"),
        "state": end["outcome"] if end else "running", "step": last.get("step", 0), "cost": last.get("cost_usd", 0),
        "branch": (end or {}).get("branch"), "verified": ver["passed"] if ver else None,
        "blocks": sum(r["kind"] == "guard_block" for r in recs), "tools": sum(r["kind"] == "tool_call" for r in recs),
        "last_kind": last.get("kind"), "last_tool": last.get("tool"),
    }


def _runs() -> list[dict]:
    dirs = sorted((p for p in RUNS.glob("2*") if (p / "trace.jsonl").exists()), reverse=True)[:60]
    return [summarize(d.name, _read(d.name)) for d in dirs]


def _watcher() -> dict:
    try:
        hb = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"alive": False, "repos": []}
    return {"alive": time.time() - hb.get("t", 0) < 20, "repos": hb.get("repos", [])}


def _pending() -> list[dict]:
    from .daemon import INBOX
    out = []
    for f in sorted(INBOX.glob("*.json")):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"type": e.get("type"), "title": e.get("title"), "attempt": e.get("attempt", 1),
                    "waits_until": e.get("not_before")})
    return out


def state() -> dict:
    sentinel = [r for r in _read("_sentinel") if r["kind"] != "run_start"][-12:]
    runs = _runs()
    return {"killed": killed(), "stop_reason": STOP_FILE.read_text().strip() if killed() else None,
            "watcher": _watcher(), "runs": runs, "pending": _pending(), "sentinel": sentinel, "now": time.time()}


def run_detail(run_id: str) -> dict:
    recs = _read(run_id)
    box = OUTBOX / run_id
    # .json files are the machine-readable twins of the .md ones (for the GitHub adapter); people read the .md
    files = {f.name: f.read_text(encoding="utf-8", errors="replace")[:100_000]
             for f in sorted(box.glob("*")) if f.is_file() and f.suffix != ".json"} if box.exists() else {}
    path = RUNS / run_id / "trace.jsonl"
    chain = verify_chain(path, run_id) if path.exists() else None
    return {"summary": summarize(run_id, recs), "records": recs, "outbox": files, "chain": chain}


def hand_over_issue(data: dict) -> dict:
    """Write an issue into the inbox, exactly as a webhook would. Validated: this is a trust boundary."""
    from .daemon import enqueue
    title, body = str(data.get("title", "")).strip(), str(data.get("body", "")).strip()
    if not 3 <= len(title) <= 200:
        raise ValueError("Give the issue a title of 3 to 200 characters.")
    if not 10 <= len(body) <= 20_000:
        raise ValueError("Describe the issue in 10 to 20,000 characters.")
    w = _watcher()
    repo = (w["repos"] or [None])[0] or ("sandbox/shop-api" if (ROOT / "sandbox" / "shop-api").is_dir() else None)
    if not repo:
        raise ValueError("No repo to file it against. Run `python -m nightshift setup-demo` first.")
    enqueue({"type": "issue", "repo": repo, "title": f"Issue: {title}", "source": "monitor", "body": body})
    return {"queued": True, "repo": repo, "watcher": w["alive"]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/json", code=200):
        data = body.encode() if isinstance(body, str) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _same_origin(self) -> bool:
        # another website open in the browser must not be able to stop the agent or file issues
        origin = self.headers.get("Origin")
        port = self.server.server_address[1]
        return origin in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(PAGE.read_text(encoding="utf-8"), "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._send(state())
        m = re.fullmatch(r"/api/run\?id=(.+)", self.path)
        if m and RUN_ID.fullmatch(m.group(1)) and (RUNS / m.group(1)).is_dir():
            return self._send(run_detail(m.group(1)))
        self._send({"error": "not found"}, code=404)

    def do_POST(self):
        if not self._same_origin():
            return self._send({"error": "cross-origin request refused"}, code=403)
        if self.path == "/api/kill":
            kill("monitor button")
            return self._send({"killed": True})
        if self.path == "/api/issue":
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._send({"error": "send JSON"}, code=415)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 64_000:
                return self._send({"error": "too large"}, code=413)
            try:
                return self._send(hand_over_issue(json.loads(self.rfile.read(n) or b"{}")))
            except (ValueError, json.JSONDecodeError) as e:
                return self._send({"error": str(e)}, code=400)
        self._send({"error": "not found"}, code=404)


def serve(port: int = 8765, background: bool = True):
    RUNS.mkdir(exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"monitor: http://127.0.0.1:{server.server_address[1]}", flush=True)
    if background:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    else:
        server.serve_forever()
    return server

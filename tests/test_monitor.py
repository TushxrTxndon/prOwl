"""The live monitor's API: what the page reads, and the two things it can change (stop, hand over an issue)."""
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

import pytest

from prowl import daemon, trace
from prowl.dashboard import serve
from prowl.demo import make_demo_repo
from prowl.models import ScriptedBackend
from prowl.sentinel import Sentinel


@pytest.fixture(scope="module")
def base():
    server = serve(port=0)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _csrf(base_url):
    with urllib.request.urlopen(base_url + "/") as r:
        html = r.read().decode()
    m = re.search(r'<meta name="prowl-token" content="([^"]+)"', html)
    return m.group(1) if m else ""


def call(url, data=None, origin=None, ctype="application/json", token="AUTO", host=None):
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), method="POST" if data is not None else "GET")
    if data is not None:
        req.add_header("Content-Type", ctype)
        if token == "AUTO":
            u = urlparse(url)
            req.add_header("X-Prowl-Token", _csrf(f"{u.scheme}://{u.netloc}"))
        elif token is not None:
            req.add_header("X-Prowl-Token", token)
    if origin is not None:
        req.add_header("Origin", origin)
    if host is not None:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as r:
            body = r.read().decode()
            return r.status, (json.loads(body) if "json" in r.headers["Content-Type"] else body)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_page_and_run_detail(base, tmp_path):
    trace.clear_kill()
    repo = tmp_path / "shop"
    make_demo_repo(repo)
    ci = next(e for e in Sentinel([str(repo)], state_file=tmp_path / "s.json").poll() if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend([{"tool": "run_tests"}, {"tool": "escalate", "args": {"reason": "r", "findings": "f"}}]), retry=False)
    status, page = call(base + "/")
    assert status == 200 and "prOwl" in page
    # the walkthrough gets the same CSRF token, so its Stop button works
    status, walk = call(base + "/walkthrough")
    tok = re.search(r'<meta name="prowl-token" content="([^"]+)"', walk)
    assert status == 200 and tok and tok.group(1) == _csrf(base) and 'id="stop"' in walk
    status, st = call(base + "/api/state")
    run = next(r for r in st["runs"] if r["id"] == res["run_id"])
    assert run["state"] == "escalated" and run["tools"] == 2 and run["type"] == "ci_failure"
    status, d = call(base + "/api/run?id=" + res["run_id"])
    assert "escalation.md" in d["outbox"] and d["records"][0]["kind"] == "run_start"
    assert call(base + "/api/run?id=../../etc")[0] == 404


def test_hand_over_issue_is_validated(base, tmp_path, monkeypatch):
    monkeypatch.setattr("prowl.dashboard._watcher", lambda: {"alive": True, "repos": [str(tmp_path)]})
    assert call(base + "/api/issue", {"title": "x", "body": "short"})[0] == 400
    assert call(base + "/api/issue", {"title": "Checkout is wrong", "body": "Charged full price for 10 mugs."},
                origin="https://evil.example")[0] == 403
    status, r = call(base + "/api/issue", {"title": "Checkout is wrong", "body": "Charged full price for 10 mugs."})
    assert status == 200 and r["queued"]
    queued = [json.loads(p.read_text()) for p in daemon.INBOX.glob("*issue.json")]
    assert any(e["title"] == "Issue: Checkout is wrong" and e["source"] == "monitor" for e in queued)


def test_stop_button_engages_kill_switch(base):
    assert call(base + "/api/kill", {}, origin="https://evil.example")[0] == 403
    assert not trace.killed()
    assert call(base + "/api/kill", {})[0] == 200 and trace.killed()
    trace.clear_kill()


def test_traversal_host_and_csrf_token_are_enforced(base):
    assert call(base + "/api/run?id=..")[0] == 404
    assert call(base + "/api/run?id=.")[0] == 404
    assert call(base + "/api/kill", {}, token=None)[0] == 403
    assert call(base + "/api/kill", {}, token="wrong-token")[0] == 403
    assert call(base + "/api/kill", {}, origin="null")[0] == 403
    assert call(base + "/api/state", host="evil.example:8765")[0] == 403


def test_hand_over_issue_rejects_unlisted_repo_and_pending_tracks_in_progress(base, tmp_path, monkeypatch):
    monkeypatch.setattr("prowl.dashboard._watcher", lambda: {"alive": True, "repos": [str(tmp_path)]})
    assert call(base + "/api/issue", {"title": "Checkout is wrong", "body": "Charged full price for 10 mugs.", "repo": "../../outside"})[0] == 400
    in_prog = daemon.INBOX / "in_progress"
    in_prog.mkdir(parents=True, exist_ok=True)
    active_file = in_prog / "20261128-000001-abcd-issue.json"
    active_file.write_text(json.dumps({"type": "issue", "repo": str(tmp_path), "title": "Active item", "body": "running"}), encoding="utf-8")
    try:
        status, st = call(base + "/api/state")
        assert status == 200
        assert str(tmp_path) in st["allowed_repos"]
        assert any(p["title"] == "Active item" and p["active"] is True for p in st["pending"])
    finally:
        active_file.unlink(missing_ok=True)


def test_resume_and_hitl_approve_endpoints(base, tmp_path, monkeypatch):
    assert call(base + "/api/kill", {})[0] == 200 and trace.killed()
    before_epoch = trace.epoch()
    status, res = call(base + "/api/resume", {})
    assert status == 200 and res["killed"] is False and res["epoch"] > before_epoch and not trace.killed()

    repo = tmp_path / "shop"
    make_demo_repo(repo)
    ci = next(e for e in Sentinel([str(repo)], state_file=tmp_path / "s2.json").poll() if e["type"] == "ci_failure")
    ci["github"] = {"slug": "acme/shop", "default_branch": "main"}
    run_res = daemon.handle(ci, ScriptedBackend([{"tool": "escalate", "args": {"reason": "r", "findings": "f"}}]), retry=False)
    box = trace.HOME / "outbox" / run_res["run_id"]
    box.mkdir(parents=True, exist_ok=True)
    (box / "github.json").write_text(
        json.dumps([{"do": "api", "path": "repos/acme/shop/issues", "what": "open", "status": "dry-run", "payload": {"title": "t", "body": "b"}}]),
        encoding="utf-8",
    )

    monkeypatch.delenv("PROWL_GITHUB_PUBLISH", raising=False)
    assert call(base + "/api/approve", {"run_id": run_res["run_id"]})[0] == 403

    monkeypatch.setenv("PROWL_GITHUB_PUBLISH", "1")
    called = []
    monkeypatch.setattr(
        "prowl.github.publish",
        lambda ev, r, live=True, run_epoch=None, approved=None: called.append((ev, r, live, run_epoch)) or [{"status": "done", "what": "open"}],
    )

    st, detail = call(base + "/api/run?id=" + run_res["run_id"])
    assert st == 200 and detail["publishing"] is True and len(detail["github_actions"]) == 1
    assert detail["delivery"] == "staged"
    assert detail["chain"]["status"] == "intact" and detail["chain"]["signed"] is True

    st, approved = call(base + "/api/approve", {"run_id": run_res["run_id"]})
    assert st == 200 and approved["ok"] is True and len(called) == 1 and called[0][2] is True
    assert approved["delivery"] == "published"

    monkeypatch.setattr("prowl.github.publish", lambda *args, **kwargs: [
        {"status": "done", "what": "branch pushed"},
        {"status": "failed: timeout", "delivery": "unknown"},
    ])
    st, incomplete = call(base + "/api/approve", {"run_id": run_res["run_id"]})
    assert st == 200 and incomplete["ok"] is False and incomplete["delivery"] == "unknown"
    assert call(base + "/api/approve", ["unexpected JSON array"])[0] == 400

    # Already-done github.json refuses duplicate approve
    (box / "github.json").write_text(
        json.dumps([{"do": "api", "path": "repos/acme/shop/issues", "what": "open", "status": "done", "payload": {"title": "t", "body": "b"}}]),
        encoding="utf-8",
    )
    assert call(base + "/api/approve", {"run_id": run_res["run_id"]})[0] == 400

    receipt = box / "github.json"
    receipt.write_text(receipt.read_text(encoding="utf-8").replace('"done"', '"dry-run"'), encoding="utf-8")
    path = trace.RUNS / run_res["run_id"] / "trace.jsonl"
    rows = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(rows[-1])
    record["sig"] = "invalid signature"
    rows[-1] = json.dumps(record)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    status, refused = call(base + "/api/approve", {"run_id": run_res["run_id"]})
    assert status == 403 and "valid trace signed" in refused["error"]


def test_content_length_bounds_and_monitor_html_controls(base):
    import http.client
    u = urlparse(base)
    tok = _csrf(base)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
    # no body: the server refuses without reading it, and Windows resets a socket closed with unread bytes,
    # which raced the 400 (about 1 in 300 runs)
    conn.request("POST", "/api/issue", body=b"", headers={
        "Content-Type": "application/json",
        "X-Prowl-Token": tok,
        "Content-Length": "not-a-number",
    })
    resp = conn.getresponse()
    resp.read()
    conn.close()
    assert resp.status == 400

    with urllib.request.urlopen(base + "/") as response:
        html = response.read().decode()
        assert "script-src 'self'" in response.headers["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert 'id="i-repo"' in html and 'src="monitor.js"' in html
    _, script = call(base + "/monitor.js")
    for needle in ('id="resume"', 'approve-publish', 'X-Prowl-Token', 'c.signed', 'base_untested'):
        assert needle in script
    assert call(base + "/api/kill", {}, token="é")[0] == 403


def test_published_site_carries_runs_and_byte_exact_traces(tmp_path):
    # python -m prowl site: the static walkthrough reads data/, and the browser re-hashes the copied trace
    from prowl.site import build_site
    from prowl.trace import RUNS
    trace.clear_kill()
    repo = tmp_path / "shop"
    make_demo_repo(repo)
    ci = next(e for e in Sentinel([str(repo)], state_file=tmp_path / "s.json").poll() if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend([{"tool": "run_tests"}, {"tool": "escalate", "args": {"reason": "r", "findings": "f"}}]), retry=False)
    out = tmp_path / "site"
    assert build_site(out, [RUNS / res["run_id"]]) == 1
    page = (out / "index.html").read_text(encoding="utf-8")
    assert '<meta name="prowl-static" content="1">' in page and '<meta name="prowl-token"' not in page
    assert 'src="walkthrough.js"' in page and "script-src 'self'" in page
    assert 'id="trace-proof"' in page and 'data-proof="truncated"' in page
    assert (out / "walkthrough.js").is_file()
    state = json.loads((out / "data" / "state.json").read_text(encoding="utf-8"))
    detail = json.loads((out / "data" / "runs" / f"{res['run_id']}.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in state["runs"]] == [res["run_id"]] and detail["summary"]["state"] == "escalated"
    assert (out / "data" / "traces" / f"{res['run_id']}.jsonl").read_bytes() == (RUNS / res["run_id"] / "trace.jsonl").read_bytes()
    assert detail["chain"]["head"] == trace.verify_chain(RUNS / res["run_id"] / "trace.jsonl", res["run_id"])["head"]


def test_poll_reuses_completed_summaries_and_detects_new_evidence(tmp_path, monkeypatch):
    from prowl import dashboard

    assert dashboard.summarize("partial", [{"kind": "run_end"}])["state"] == "incomplete"

    monkeypatch.setattr(dashboard, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(dashboard, "OUTBOX", tmp_path / "outbox")
    run = "20261129-poll"
    path = dashboard.RUNS / run / "trace.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"kind":"run_start"}\n', encoding="utf-8")
    calls = []
    read = dashboard._read
    monkeypatch.setattr(dashboard, "_read", lambda name: calls.append(name) or read(name))
    initial, = dashboard._runs()
    assert dashboard._runs() == [initial] and calls == [run]
    with path.open("a", encoding="utf-8") as f:
        f.write('{"kind":"run_end","outcome":"escalated"}\n')
    finished, = dashboard._runs()
    assert finished["state"] == "escalated" and finished["revision"] != initial["revision"]
    receipt = dashboard.OUTBOX / run / "github.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text('[{"status":"dry-run"}]', encoding="utf-8")
    staged, = dashboard._runs()
    assert staged["revision"] != finished["revision"] and staged["delivery"] == "staged"
    assert calls == [run, run]


def test_allowed_repos_excludes_unwatched_demo_and_escapes_trace_fields(tmp_path, monkeypatch):
    import pathlib
    from prowl import dashboard

    demo_git = tmp_path / "sandbox" / "shop-api" / ".git"
    demo_git.mkdir(parents=True)
    monkeypatch.setattr(dashboard, "ROOT", tmp_path)
    monkeypatch.setattr(dashboard, "_watcher", lambda: {"alive": False, "repos": []})
    assert dashboard._allowed_repos() == []

    js = pathlib.Path("prowl/static/walkthrough.js").read_text(encoding="utf-8")
    assert "73 ms" not in js and "33 ms" not in js
    assert "esc(x.r.stopped_after_ms)" in js
    assert 'esc(plural(x.r.steps, "step"))' in js
    assert "esc(hhmm(r.started))" in js


def test_query_string_routing_server_day_and_frontend_pr_tools(base, tmp_path):
    import pathlib

    st_w, walk = call(base + "/walkthrough?view=stop")
    assert st_w == 200 and "prOwl" in walk
    st_r, root = call(base + "/?tab=activity")
    assert st_r == 200 and "prOwl" in root
    assert call(base + "/../etc/passwd?x=1")[0] == 404

    st_s, state_data = call(base + "/api/state")
    assert st_s == 200 and re.fullmatch(r"\d{8}", str(state_data.get("server_day", "")))
    if state_data["runs"]:
        rid = state_data["runs"][0]["id"]
        st_d, detail = call(base + f"/api/run?id={rid}&extra=1")
        assert st_d == 200 and detail["summary"]["id"] == rid

    mon_js = pathlib.Path("prowl/static/monitor.js").read_text(encoding="utf-8")
    for tool_name in ("review_changes", "read_diff", "compare_tests", "who_uses", "S.server_day", "Replay (recorded decisions)"):
        assert tool_name in mon_js
    walk_js = pathlib.Path("prowl/static/walkthrough.js").read_text(encoding="utf-8")
    assert "Replay (recorded decisions)" in walk_js

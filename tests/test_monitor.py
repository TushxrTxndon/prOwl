"""The live monitor's API: what the page reads, and the two things it can change (stop, hand over an issue)."""
import json
import urllib.error
import urllib.request

import pytest

from nightshift import daemon, trace
from nightshift.dashboard import serve
from nightshift.demo import make_demo_repo
from nightshift.models import ScriptedBackend
from nightshift.sentinel import Sentinel


@pytest.fixture(scope="module")
def base():
    server = serve(port=0)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def call(url, data=None, origin=None, ctype="application/json"):
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), method="POST" if data is not None else "GET")
    if data is not None:
        req.add_header("Content-Type", ctype)
    if origin:
        req.add_header("Origin", origin)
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
    assert status == 200 and "Nightshift" in page
    status, st = call(base + "/api/state")
    run = next(r for r in st["runs"] if r["id"] == res["run_id"])
    assert run["state"] == "escalated" and run["tools"] == 2 and run["type"] == "ci_failure"
    status, d = call(base + "/api/run?id=" + res["run_id"])
    assert "escalation.md" in d["outbox"] and d["records"][0]["kind"] == "run_start"
    assert call(base + "/api/run?id=../../etc")[0] == 404


def test_hand_over_issue_is_validated(base, tmp_path, monkeypatch):
    monkeypatch.setattr("nightshift.dashboard._watcher", lambda: {"alive": True, "repos": [str(tmp_path)]})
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

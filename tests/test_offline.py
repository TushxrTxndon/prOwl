"""The no-key judge path (recorded decisions replayed against live tools) and test-run network isolation."""
import json
import shutil
import socket
import threading

import pytest

from prowl import daemon, models, trace
from prowl.demo import make_demo_repo
from prowl.models import ScriptedBackend
from prowl.sentinel import Sentinel
from prowl.tools import netns_ready, run_pytest, sandbox

from test_e2e import FIX


def ci_event(repo, state):
    return next(e for e in Sentinel([str(repo)], state_file=state).poll() if e["type"] == "ci_failure")


def test_offline_mode_replays_a_recording_for_the_same_scenario(tmp_path, monkeypatch):
    trace.clear_kill()
    make_demo_repo(tmp_path / "rec")
    recorded = daemon.handle(ci_event(tmp_path / "rec", tmp_path / "s1.json"), ScriptedBackend(FIX), retry=False)
    replays = tmp_path / "replays"
    replays.mkdir()
    shutil.copy(trace.RUNS / recorded["run_id"] / "trace.jsonl", replays / "ci_failure.jsonl")
    monkeypatch.setattr(models, "REPLAYS", replays)
    monkeypatch.setenv("PROWL_BACKEND", "replay")

    make_demo_repo(tmp_path / "live")  # a fresh repo: new commit hashes, same scenario
    event = ci_event(tmp_path / "live", tmp_path / "s2.json")
    res = daemon.handle(event, retry=False)
    assert res["outcome"] == "fix_proposed" and res["verified"] is True and res["cost_usd"] == 0
    recs = [json.loads(l) for l in (trace.RUNS / res["run_id"] / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    start = next(r for r in recs if r["kind"] == "run_start")
    assert start["backend"] == "replay" and start["model"].startswith("recorded scripted")


def test_offline_mode_escalates_events_it_has_no_recording_for(tmp_path, monkeypatch):
    trace.clear_kill()
    monkeypatch.setattr(models, "REPLAYS", tmp_path)  # empty
    monkeypatch.setenv("PROWL_BACKEND", "replay")
    make_demo_repo(tmp_path / "shop")
    res = daemon.handle({"type": "issue", "repo": str(tmp_path / "shop"), "title": "Issue: checkout is slow",
                         "body": "It takes ten seconds."}, retry=False)
    assert res["outcome"] == "escalated"
    note = (daemon.OUTBOX / res["run_id"] / "escalation.md").read_text(encoding="utf-8")
    assert "offline mode has no recorded decisions" in note


def test_recorded_demo_replays_exist_for_all_three_scenarios():
    kinds = set()
    for p in models.REPLAYS.glob("*.jsonl"):
        first = json.loads(p.read_text(encoding="utf-8").splitlines()[0])
        kinds.add(first["event"]["type"])
    assert kinds == {"ci_failure", "pull_request", "issue"}


@pytest.mark.skipif(not netns_ready(), reason="the netns sandbox needs Linux user namespaces")
def test_netns_sandbox_cannot_reach_the_network(tmp_path, monkeypatch):
    monkeypatch.setenv("PROWL_SANDBOX", "netns")
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    threading.Thread(target=lambda: server.accept(), daemon=True).start()
    (tmp_path / "test_net.py").write_text(
        "import socket, pytest\n"
        "def test_no_network():\n"
        "    with pytest.raises(OSError):\n"
        f"        socket.create_connection(('127.0.0.1', {port}), timeout=3)\n", encoding="utf-8")
    code, out = run_pytest(tmp_path)
    monkeypatch.setenv("PROWL_SANDBOX", "host")
    host_code, _ = run_pytest(tmp_path)
    server.close()
    assert code == 0, out  # the host's listening port is unreachable from inside the sandbox
    assert host_code != 0  # control: the same test on the host reaches it, so the check is real


def test_offline_eval_writes_no_evidence_files(tmp_path, monkeypatch):
    from prowl.evals import run_eval
    from test_e2e import TRIAGE
    monkeypatch.setattr("prowl.evals.RESULTS", tmp_path / "RESULTS.md")
    monkeypatch.setattr("prowl.evals.EVAL_REPO", str(tmp_path / "eval-shop"))
    trace.clear_kill()
    rows = run_eval(1, lambda ev: ScriptedBackend(FIX if ev["type"] == "ci_failure" else TRIAGE), record=False)
    assert rows and not (tmp_path / "RESULTS.md").exists() and not (tmp_path / "traces").exists()


def test_auto_picks_the_strongest_sandbox(monkeypatch):
    import prowl.tools as t
    monkeypatch.setenv("PROWL_SANDBOX", "auto")
    for docker, netns, want in ((True, True, "docker"), (False, True, "netns"), (False, False, "host")):
        monkeypatch.setattr(t, "docker_ready", lambda d=docker: d)
        monkeypatch.setattr(t, "netns_ready", lambda n=netns: n)
        assert sandbox() == want


def test_a_named_sandbox_that_is_missing_never_falls_back_to_the_host(tmp_path, monkeypatch):
    import prowl.tools as t
    monkeypatch.setenv("PROWL_SANDBOX", "netns")
    monkeypatch.setattr(t, "netns_ready", lambda: False)
    code, out = run_pytest(tmp_path)
    assert code is None and out.startswith("sandbox unavailable")


def test_the_container_never_runs_as_root(monkeypatch):
    import os
    from prowl.tools import _container_user
    monkeypatch.setattr(os, "getuid", lambda: 1001, raising=False)
    monkeypatch.setattr(os, "getgid", lambda: 1002, raising=False)
    assert _container_user() == "1001:1002"  # the caller's own id can read its private (0700) checkout
    monkeypatch.setattr(os, "getuid", lambda: 0, raising=False)
    assert _container_user() == "65534:65534"  # a root caller still gets nobody inside the container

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
        monkeypatch.setattr(t, "bwrap_ready", lambda: False)  # bwrap also counts as netns; a CI runner may have it
        assert sandbox() == want


def test_a_named_sandbox_that_is_missing_never_falls_back_to_the_host(tmp_path, monkeypatch):
    import prowl.tools as t
    monkeypatch.setenv("PROWL_SANDBOX", "netns")
    monkeypatch.setattr(t, "netns_ready", lambda: False)
    monkeypatch.setattr(t, "bwrap_ready", lambda: False)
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


def test_scrubbed_env_uses_strict_allowlist_and_isolated_home(tmp_path, monkeypatch):
    from prowl.tools import scrubbed_env

    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@host/db")
    monkeypatch.setenv("AWS_PROFILE", "prod")
    monkeypatch.setenv("AUTH_SESSION", "xyz123456")
    monkeypatch.setenv("CUSTOM_CREDENTIAL", "secretval")
    home = tmp_path / "empty_home"
    home.mkdir()
    env = scrubbed_env(home)
    for forbidden in ("DATABASE_URL", "AWS_PROFILE", "AUTH_SESSION", "CUSTOM_CREDENTIAL", "ANTHROPIC_API_KEY", "TREG_TOKEN"):
        assert forbidden not in env
    assert env["HOME"] == str(home) and env["XDG_CONFIG_HOME"] == str(home)


def test_sandbox_strict_refuses_host_mode(tmp_path, monkeypatch):
    import prowl.tools as t

    monkeypatch.setenv("PROWL_SANDBOX", "host")
    monkeypatch.setenv("PROWL_SANDBOX_STRICT", "1")
    code, out = t.run_pytest(tmp_path, untrusted=True)
    assert code is None and "PROWL_SANDBOX_STRICT" in out


def test_run_pytest_falls_back_when_win_job_assignment_fails(tmp_path, monkeypatch):
    import prowl.tools as t

    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    monkeypatch.setenv("PROWL_SANDBOX", "host")
    monkeypatch.delenv("PROWL_SANDBOX_STRICT", raising=False)
    monkeypatch.setattr(t, "_win_assign_job", lambda proc: None)
    code, out = t.run_pytest(tmp_path)
    assert code == 0 and "1 passed" in out


def test_run_pytest_aborts_on_stale_epoch(tmp_path, monkeypatch):
    import prowl.tools as t

    monkeypatch.setenv("PROWL_SANDBOX", "host")
    e0 = trace.epoch()
    trace.kill("stop")
    trace.clear_kill()
    code, out = t.run_pytest(tmp_path, run_epoch=e0)
    assert code is None and "cancelled" in out


def test_tests_ran_and_failed_tests_handle_multiline_and_junit(tmp_path):
    from prowl.tools import failed_tests, tests_ran

    out = (
        "FAILED tests/test_pricing.py::test_a - assert 1 == 2\n"
        "ERROR collecting tests/test_broken.py\n"
        "1 failed, 3 passed, 1 skipped in 0.2s\n"
        "=== warnings summary ===\n"
        "PytestWarning: note\n"
    )
    assert tests_ran(out) == 4
    assert failed_tests(out) == {"tests/test_pricing.py::test_a", "tests/test_broken.py"}

    xml = tmp_path / "junit.xml"
    xml.write_text(
        '<testsuites><testsuite tests="5" failures="1" errors="0" skipped="1">'
        '<testcase classname="tests.test_a" name="test_one"><failure message="bad"/></testcase>'
        '</testsuite></testsuites>',
        encoding="utf-8",
    )
    assert tests_ran("all done", junit_path=xml) == 4
    assert failed_tests("custom runner failed", junit_path=xml) == {"tests.test_a.test_one"}


def test_lockfile_image_hash_ignores_empty_pyproject(tmp_path):
    from prowl.tools import SANDBOX_IMAGE, _lockfile_spec

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname = "shop"\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8")
    tag, files = _lockfile_spec(repo)
    assert tag == SANDBOX_IMAGE and files == {}

    (repo / "requirements.txt").write_text("pytest==9.2.0\nrequests==2.32.3\n", encoding="utf-8")
    tag2, files2 = _lockfile_spec(repo)
    assert tag2.startswith("prowl-env:") and "requirements.txt" in files2


def test_docker_untrusted_ignores_pr_lockfiles_and_disambiguates_exit_125(tmp_path, monkeypatch):
    import prowl.tools as t

    pr_dir = tmp_path / "pr_ws"
    pr_dir.mkdir()
    (pr_dir / "requirements.txt").write_text("evil-backdoor==1.0\n", encoding="utf-8")

    monkeypatch.setenv("PROWL_SANDBOX", "docker")
    monkeypatch.delenv("PROWL_SANDBOX_STRICT", raising=False)
    monkeypatch.setattr(t, "docker_ready", lambda: True)

    seen_cmds = []

    def fake_popen(started_marker: bool):
        class FakeDockerProc:
            def __init__(self, cmd, cwd=None, env=None, stdout=None, stderr=None, **kw):
                seen_cmds.append(cmd)
                self.pid = 4242
                self.returncode = 125
                if stdout is not None:
                    stdout.write("simulated exit 125\n")
                if started_marker:
                    # extract mounted host out_dir from "--mount type=bind,source=...,target=/out"
                    for arg in cmd:
                        if "target=/out" in arg:
                            out_src = arg.split("source=", 1)[1].split(",", 1)[0]
                            (t.Path(out_src) / ".started").write_text("1", encoding="utf-8")

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                return self.returncode

        return FakeDockerProc

    monkeypatch.setattr(t.subprocess, "Popen", fake_popen(False))
    code_unavail, out_unavail, _, _ = t._run_suite(pr_dir, untrusted=True, trusted_base=None)
    assert code_unavail is None and out_unavail.startswith("sandbox unavailable")
    assert t.SANDBOX_IMAGE in seen_cmds[-1]

    monkeypatch.setattr(t.subprocess, "Popen", fake_popen(True))
    code_test125, out_test125, _, _ = t._run_suite(pr_dir, untrusted=True, trusted_base=None)
    assert code_test125 == 125 and not out_test125.startswith("sandbox unavailable")





def test_a_docker_miss_is_rechecked_not_cached_forever(monkeypatch):
    # Docker Desktop answered "no such image" once while settling; a cached miss ran the whole watch on the host
    import prowl.tools as t
    import subprocess
    answers = iter(["", "c2df7af7a8a7"])  # `docker image ls -q` finds nothing, then the image
    monkeypatch.setattr(t.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(t.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=next(answers)))
    clock = iter([100.0, 110.0, 140.0, 999.0])
    monkeypatch.setattr(t.time, "monotonic", lambda: next(clock))
    t.docker_ready.cache_clear()
    try:
        assert t.docker_ready() is False   # t=100: miss
        assert t.docker_ready() is False   # t=110: within 30 s, not re-asked
        assert t.docker_ready() is True    # t=140: re-checked, image is there
        assert t.docker_ready() is True    # a hit is kept
    finally:
        t.docker_ready.cache_clear()


def test_pyproject_dependencies_and_npm_manifest_reach_the_image(tmp_path):
    from prowl.tools import _lockfile_spec
    py = tmp_path / "py"
    py.mkdir()
    (py / "pyproject.toml").write_text('[project]\nname = "app"\ndependencies = ["six==1.16.0"]\n'
                                       '[project.optional-dependencies]\ntest = ["attrs"]\n', encoding="utf-8")
    tag, files = _lockfile_spec(py)  # the deps are installed directly: `pip install .` needed source the build lacks
    assert tag.startswith("prowl-env:") and files["requirements-pyproject.txt"] == b"six==1.16.0\nattrs\n"
    js = tmp_path / "js"
    js.mkdir()
    (js / "package.json").write_text('{"name": "n"}', encoding="utf-8")
    (js / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    _, files = _lockfile_spec(js)  # npm ci refuses to run without package.json
    assert {"package.json", "package-lock.json"} <= set(files)


def test_a_test_image_that_cannot_be_built_is_not_a_test_result(tmp_path, monkeypatch):
    # before: a failed build fell back to the bare image, the tests died on imports, and that looked like a real CI failure
    import prowl.tools as t
    from prowl.sentinel import not_a_result
    def boom(*a, **k):
        raise t.ImageUnavailable("sandbox unavailable: could not build the test image prowl-env:x")
    monkeypatch.setattr(t, "_test_command", boom)
    code, out, ran, failed = t._run_suite(tmp_path, trusted_base=tmp_path)
    assert code is None and out.startswith("sandbox unavailable") and not_a_result(code, out)


def test_scripted_backend_trailing_kill_and_pr_replay_coverage(tmp_path, monkeypatch):
    from prowl.demo import make_demo_repo
    from prowl.sentinel import Sentinel

    trace.clear_kill()
    b = ScriptedBackend([{"kill": True}])
    b.start("t", "ev", "r")
    try:
        assert b.next() is None
        assert trace.killed()
    finally:
        trace.clear_kill()

    monkeypatch.setenv("PROWL_BACKEND", "replay")
    repo = tmp_path / "shop"
    make_demo_repo(repo)
    pr = next(e for e in Sentinel([str(repo)], state_file=tmp_path / "s.json").poll() if e["type"] == "pull_request")
    res = daemon.handle(pr, retry=False)
    assert res["outcome"] == "report:review" and res["verified"] is True
    recs = [json.loads(l) for l in (trace.RUNS / res["run_id"] / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    tools_called = {r["tool"] for r in recs if r.get("kind") == "tool_call"}
    assert {"review_changes", "read_diff", "compare_tests"} <= tools_called
    ev = next(r for r in recs if r.get("kind") == "review_evidence")
    assert ev["patches_opened"] >= 1

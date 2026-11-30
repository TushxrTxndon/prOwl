"""The Claude Code backend must never hand the model Claude Code's own tools, hooks or settings."""
import json

import pytest

from prowl.models import BackendError, ClaudeCodeBackend


class FakeProc:
    calls = []

    def __init__(self, cmd, cwd, env, **kw):
        FakeProc.calls.append({"cmd": cmd, "cwd": cwd, "env": env})
        self.pid = 0

    def communicate(self, prompt):
        FakeProc.calls[-1]["prompt"] = prompt
        return FakeProc.reply, ""


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setattr("prowl.models.subprocess.Popen", FakeProc)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "parent")
    FakeProc.calls = []
    b = ClaudeCodeBackend("claude.exe", "sonnet", "SYSTEM")
    b.start("Fix CI", "<untrusted_event>log</untrusted_event>", "run1")
    return b


def test_isolated_invocation_and_parsed_action(backend):
    FakeProc.reply = json.dumps({"is_error": False, "result": '{"notes":"n","tool":"run_tests","args":{}}',
                                 "total_cost_usd": 0.01, "usage": {"input_tokens": 5, "output_tokens": 7},
                                 "modelUsage": {"claude-sonnet-5-5": {}}})
    r = backend.next()
    call = FakeProc.calls[-1]
    cmd = call["cmd"]
    assert cmd[cmd.index("--tools") + 1] == ""  # no built-in tools at all
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert "disableAllHooks" in cmd[cmd.index("--settings") + 1]
    assert {"-p", "--strict-mcp-config", "--no-session-persistence", "--max-budget-usd"} <= set(cmd)
    assert "CLAUDECODE" not in call["env"] and "CLAUDE_CODE_SESSION_ID" not in call["env"]
    assert list(backend.dir.iterdir()) == [backend.dir / "system.txt"]  # empty working dir apart from the prompt
    assert "STEP 0 RESULT" in call["prompt"] and "log" in call["prompt"]
    assert r.calls[0].name == "run_tests" and r.cost == 0.01 and r.served_by == "claude-sonnet-5-5"


def test_protocol_lists_allowed_values():
    from prowl.models import json_protocol
    from prowl.tools import TOOLS
    assert ("post_report(kind: diagnosis|review|triage, title, body, verdict: request_changes|comment|approve, "
            "findings: [{path, line, severity: high|medium|low, body, side: LEFT|RIGHT, suggestion}])") in json_protocol(TOOLS)


@pytest.mark.parametrize("msg,fatal", [("Not logged in · Please run /login", True),
                                       ("Claude usage limit reached", True), ("Overloaded", False)])
def test_errors_are_classified(backend, msg, fatal):
    FakeProc.reply = json.dumps({"is_error": True, "result": msg})
    with pytest.raises(BackendError) as e:
        backend.next()
    assert e.value.fatal is fatal


def test_claude_code_kill_switch_aborts_waiting_process(backend, monkeypatch):
    import time
    from prowl import trace

    class HangingProc:
        def __init__(self, *a, **kw):
            self.pid = 99999

        def communicate(self, prompt):
            trace.kill("test abort")
            time.sleep(2.0)
            return "", ""

    killed_procs = []
    monkeypatch.setattr("prowl.models.subprocess.Popen", HangingProc)
    monkeypatch.setattr("prowl.tools._kill_tree", lambda p: killed_procs.append(p.pid))
    try:
        assert backend.next() is None and killed_procs == [99999]
    finally:
        trace.clear_kill()


def test_claude_code_kill_reaps_process_with_wait(backend, monkeypatch):
    import time
    from prowl import trace

    class ReapableProc:
        def __init__(self, *a, **kw):
            self.pid = 77777
            self._handle = None
            self.waited = False
            self._rc = None

        def communicate(self, prompt):
            trace.kill("reap test")
            time.sleep(0.5)
            return "", ""

        def wait(self, timeout=None):
            self.waited = True
            self._rc = -9
            return self._rc

        def poll(self):
            return self._rc

    procs = []

    def spawn(*a, **kw):
        p = ReapableProc(*a, **kw)
        procs.append(p)
        return p

    monkeypatch.setattr("prowl.models.subprocess.Popen", spawn)
    monkeypatch.setattr("prowl.tools._kill_tree", lambda p, job=None: None)
    try:
        assert backend.next() is None
        assert procs and procs[0].waited is True and procs[0].poll() is not None
    finally:
        trace.clear_kill()


def test_anthropic_stream_watchdog_closes_stream_on_kill(monkeypatch):
    import sys
    import threading
    import time
    import types
    from prowl import trace
    from prowl.models import AnthropicBackend

    closed_evt = threading.Event()
    entered_evt = threading.Event()

    class FakeStream:
        def __init__(self):
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            entered_evt.set()
            closed_evt.wait(2.0)
            return iter(())

        def close(self):
            self.closed = True
            closed_evt.set()

        def get_final_message(self):
            raise AssertionError("should not finalize after kill")

    fake_stream = FakeStream()

    class FakeClient:
        def __init__(self):
            self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=lambda **kw: fake_stream))

    fake_mod = types.SimpleNamespace(
        Anthropic=FakeClient,
        AuthenticationError=type("AuthenticationError", (Exception,), {}),
        PermissionDeniedError=type("PermissionDeniedError", (Exception,), {}),
        NotFoundError=type("NotFoundError", (Exception,), {}),
        BadRequestError=type("BadRequestError", (Exception,), {}),
        APIError=type("APIError", (Exception,), {}),
    )
    monkeypatch.setitem(sys.modules, "anthropic", fake_mod)

    trace.clear_kill()
    b = AnthropicBackend("claude-opus-5-5", "high", "SYS", [])
    b.run_epoch = trace.epoch()
    b.start("Fix", "ev", "r1")

    def trigger_kill():
        entered_evt.wait(1.0)
        time.sleep(0.03)
        trace.kill("abort stream")

    t = threading.Thread(target=trigger_kill, daemon=True)
    t.start()
    try:
        t0 = time.time()
        res = b.next()
        assert res is None and fake_stream.closed and (time.time() - t0) < 1.0
    finally:
        t.join(1.0)
        trace.clear_kill()

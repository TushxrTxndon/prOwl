"""The Claude Code backend must never hand the model Claude Code's own tools, hooks or settings."""
import json

import pytest

from nightshift.models import BackendError, ClaudeCodeBackend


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
    monkeypatch.setattr("nightshift.models.subprocess.Popen", FakeProc)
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
    from nightshift.models import json_protocol
    from nightshift.tools import TOOLS
    assert ("post_report(kind: diagnosis|review|triage, title, body, verdict: request_changes|comment|approve, "
            "findings: [{path, line, severity: high|medium|low, body, suggestion}])") in json_protocol(TOOLS)


@pytest.mark.parametrize("msg,fatal", [("Not logged in · Please run /login", True),
                                       ("Claude usage limit reached", True), ("Overloaded", False)])
def test_errors_are_classified(backend, msg, fatal):
    FakeProc.reply = json.dumps({"is_error": True, "result": msg})
    with pytest.raises(BackendError) as e:
        backend.next()
    assert e.value.fatal is fatal

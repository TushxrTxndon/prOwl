"""The Treg route has hard limits (500-char fields, 10-message history, no native tools).
These tests prove every request we send fits them, through a full run on the real tools."""
import json

import pytest

from prowl import agent, daemon, trace
from prowl.agent import SYSTEM_COMPACT
from prowl.demo import make_demo_repo
from prowl.models import BackendError, TregBackend, parse_action
from prowl.sentinel import Sentinel


def dfs_body(text: str, code: int = 20000) -> bytes:
    """A DataForSEO llm_responses/live answer, as Treg relays it."""
    return json.dumps({"status_code": 20000, "tasks": [{"status_code": code, "status_message": "Ok.", "cost": 0.02,
        "result": [{"model_name": "claude-opus-5", "input_tokens": 900, "output_tokens": 120, "items": [
            {"type": "reasoning", "sections": [{"type": "summary_text", "text": "thinking"}]},
            {"type": "message", "sections": [{"type": "text", "text": text}]}]}]}]}).encode()


class FakeTreg:
    """Plays one scripted model answer per call and checks each request against the route's limits."""

    def __init__(self, answers, statuses=None):
        self.answers, self.statuses, self.requests = list(answers), list(statuses or []), []

    def __call__(self, url, headers, body, timeout):
        assert url.endswith("claude-llm-responses-live") and headers["X-Treg-Token"] == "tok"
        task = json.loads(body)
        assert isinstance(task, list) and len(task) == 1
        t = task[0]
        self.requests.append(t)
        nbytes = lambda s: len(s.encode("utf-8"))  # probed live: UTF-8 bytes, 499 accepted, 500 rejected
        assert nbytes(t["system_message"]) < 500 and nbytes(t["user_prompt"]) < 500
        chain = t["message_chain"]
        assert len(chain) <= 10 and chain[0]["role"] == "user" and chain[-1]["role"] == "ai"
        assert all(nbytes(m["message"]) < 500 for m in chain)
        assert all(a["role"] != b["role"] for a, b in zip(chain, chain[1:]))  # strictly alternating
        if self.statuses:
            status = self.statuses.pop(0)
            if status != 200:
                return status, {}, b'{"error":"busy"}'
        return 200, {"x-treg-cost-micro": "21000"}, dfs_body(self.answers.pop(0))


def act(tool, notes="", **args):
    return "Here is my action:\n```json\n" + json.dumps({"notes": notes, "tool": tool, "args": args}) + "\n```"


def treg(answers, **kw):
    b = TregBackend("tok", "claude-opus-5", SYSTEM_COMPACT, transport=FakeTreg(answers, **kw))
    b.backoff = (0, 0, 0)
    return b


def test_compact_system_prompt_fits_the_route():
    assert len(SYSTEM_COMPACT.encode("utf-8")) < 500
    for kind in agent.TASKS_SHORT:
        assert len(agent.build_compact_system(kind).encode("utf-8")) < 500
        assert len(agent.build_task({"type": kind, "repo": "x", "title": "t" * 200}, compact=True).encode("utf-8")) <= 450
    pr_sys = agent.build_compact_system("pull_request")
    for tool_name in ("review_changes", "read_diff", "compare_tests", "who_uses"):
        assert tool_name in pr_sys


def test_compact_prompt_utf8_bytes_and_treg_tools_documented():
    raw = SYSTEM_COMPACT.encode("utf-8")
    assert len(raw) < 500
    for required in ("push_fixup", "verdict", "findings", "propose_fix only after run_tests passes."):
        assert required in SYSTEM_COMPACT
    assert "severity:high|medium|low" in agent.TASKS_SHORT["pull_request"]


def test_treg_notes_survive_long_task_and_empty_obs_becomes_dash():
    b = TregBackend("tok", "claude-opus-5", SYSTEM_COMPACT, transport=FakeTreg([]))
    b.start("pull_request: " + ("x" * 450), "initial_event", "r1")
    b.notes = "KEY_FACT_ABC"
    b.history.append({"action": '{"tool":"list_files","args":{"path":"empty"}}', "obs": ""})
    b.history.append({"action": '{"tool":"search","args":{"pattern":"foo"}}', "obs": ""})
    body = b.request_body()[0]
    assert "KEY_FACT_ABC" in body["message_chain"][-1]["message"]  # with the model's latest reply, where it wrote them
    assert all(m["message"] for m in body["message_chain"])
    assert body["user_prompt"].startswith("-")


def test_full_notes_never_push_the_task_rules_out():
    # live Treg round: once notes filled up, only 156 bytes of the PR task survived, so the model posted the review
    # (which ends the run) before push_fixup and guessed the finding shape
    task = agent.build_task({"type": "pull_request", "repo": "x", "title": "Review pr/42-partial-refunds: " + "t" * 60}, compact=True)
    b = TregBackend("tok", "claude-opus-5", SYSTEM_COMPACT, transport=FakeTreg([]))
    b.start(task, "initial_event", "r1")
    b.notes = "n" * 300
    b.history.append({"action": '{"tool":"edit_file","args":{"path":"shop/orders.py","old_text":"' + "o" * 120 +
                      '","new_text":"' + "w" * 120 + '"}}', "obs": "edited"})
    chain = b.request_body()[0]["message_chain"]
    assert task in chain[0]["message"] and "push_fixup(title,explanation), then review" in chain[0]["message"]
    assert "NOTES: nnn" in chain[-1]["message"] and all(len(m["message"].encode()) < 500 for m in chain)


def test_parse_action_finds_json_in_prose():
    obj, args = parse_action('Thinking... {"notes": "n", "tool": "run_tests", "args": {}} trailing {broken')
    assert obj["tool"] == "run_tests" and args == {}
    assert parse_action("no json here") == (None, None)


def test_full_fix_through_the_treg_protocol(tmp_path):
    trace.clear_kill()
    repo = tmp_path / "shop"
    make_demo_repo(repo)
    ci = next(e for e in Sentinel([str(repo)], state_file=tmp_path / "s.json").poll() if e["type"] == "ci_failure")
    answers = [
        act("run_tests", "reproducing → threshold test fails at qty=10 ≥ 10 → expected 9000 £/€ " * 6),  # long, non-ASCII notes
        act("search", "fails at qty=10", pattern="BULK_THRESHOLD"),
        act("read_file", "pricing.py line 10 uses >", path="shop/pricing.py", start_line=5, end_line=12),
        "I think the bug is the comparison.",  # not JSON: the loop must recover
        act("edit_file", "fix: > to >=", path="shop/pricing.py", old_text="qty > BULK_THRESHOLD", new_text="qty >= BULK_THRESHOLD"),
        act("run_tests", "verify"),
        act("propose_fix", "done", title="Bulk discount at 10 items", explanation="Off-by-one in shop/pricing.py."),
    ]
    backend = treg(answers, statuses=[200, 503, 200])  # one transient 503 is retried transparently
    res = daemon.handle(ci, backend, retry=False)
    assert res["outcome"] == "fix_proposed" and res["verified"] is True
    reqs = backend.transport.requests
    assert len(reqs) == 8  # 7 answers + 1 retried call
    # notes are the model's own memory: what it wrote at step 3 is in front of it at step 4 (request 4, after the retry)
    assert "pricing.py line 10" in reqs[4]["message_chain"][-1]["message"]
    assert res["cost_usd"] == pytest.approx(7 * 0.021)


def test_dataforseo_errors_are_classified():
    b = treg([])
    b.transport = lambda *a: (200, {}, dfs_body("", code=40501))
    b.start("t", "<untrusted_event>x</untrusted_event>", "r")
    with pytest.raises(BackendError) as e:
        b.next()
    assert e.value.fatal  # bad model name: retrying will not help
    b.transport = lambda *a: (402, {}, b'{"error":"insufficient_balance"}')
    with pytest.raises(BackendError) as e:
        b.next()
    assert e.value.fatal and "402" in str(e.value)

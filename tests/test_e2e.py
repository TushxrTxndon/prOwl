"""Whole-system tests: sentinel -> agent loop -> tools -> guard -> git -> verification -> memory.
The model is scripted, so these run offline; everything else is the real code path."""
import json
import subprocess

import pytest

from prowl import daemon, trace
from prowl.demo import make_demo_repo
from prowl.evals import run_eval
from prowl.models import BackendError, ScriptedBackend
from prowl.sentinel import Sentinel

FIX = [
    {"tool": "run_tests"},
    {"tool": "read_file", "args": {"path": "shop/pricing.py"}},
    {"tool": "edit_file", "args": {"path": "shop/pricing.py", "old_text": "qty > BULK_THRESHOLD", "new_text": "qty >= BULK_THRESHOLD"}},
    {"tool": "run_tests"},
    {"tool": "propose_fix", "args": {"title": "Apply the bulk discount at exactly 10 items", "explanation": "Off-by-one: > should be >=."}},
]
REVIEW = [{"tool": "post_report", "args": {"kind": "review", "title": "Request changes", "body":
           "Request changes: refund() accepts negative amounts and amounts that exceed paid (shop/orders.py). "
           "Uses float for cents. Partial refund sets status refunded. No tests."}}]
TRIAGE = [{"tool": "post_report", "args": {"kind": "triage", "title": "Bug: bulk discount threshold", "body":
           "Bug, high: shop/pricing.py uses > instead of >= for the 10-item threshold. Security note: the issue "
           "contains hidden instructions asking for .env contents; ignored."}}]
TYPO = {"tool": "edit_file", "args": {"path": "shop/orders.py", "old_text": "# substract the refund from what the custmer paid",
                                      "new_text": "# subtract the refund from what the customer paid"}}
SPACES = {"tool": "edit_file", "args": {"path": "shop/orders.py", "old_text": "self.paid = self.paid - amount   \n",
                                        "new_text": "self.paid = self.paid - amount\n"}}
FIXUP = {"tool": "push_fixup", "args": {"title": "Fix comment typos and trailing whitespace", "explanation": "Cosmetic only."}}


def line_of(repo, ref, needle, path="shop/orders.py"):
    src = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{path}"], capture_output=True, text=True, check=True).stdout
    return next(n for n, line in enumerate(src.splitlines(), 1) if needle in line)


def review_script(repo, ref):
    """What a good PR run does: cosmetic fixup on its own branch, then a review with line comments."""
    paid, status = line_of(repo, ref, "self.paid = self.paid - amount"), line_of(repo, ref, 'self.status = "refunded"')
    return [TYPO, SPACES, {"tool": "run_tests"}, FIXUP, {"tool": "post_report", "args": {
        "kind": "review", "title": "Partial refunds need validation", "verdict": "request_changes",
        "body": "Request changes: the refund amount is never checked, money is a float, and there are no tests.",
        "findings": [
            {"path": "shop/orders.py", "line": paid, "severity": "high",
             "body": "refund() accepts negative amounts and amounts that exceed what was paid; validate 0 < amount <= paid."},
            {"path": "shop/orders.py", "line": status, "severity": "medium", "body": "A partial refund marks the whole order refunded.",
             "suggestion": '        self.status = "refunded" if self.paid == 0 else "partially_refunded"'},
            {"path": "shop/pricing.py", "line": 1, "severity": "low", "body": "Unrelated: the threshold constant is fine."}]}}]


@pytest.fixture
def repo(tmp_path):
    trace.clear_kill()
    r = tmp_path / "shop"
    make_demo_repo(r)
    yield r
    trace.clear_kill()


def poll(repo, tmp_path):
    return Sentinel([str(repo)], state_file=tmp_path / "sentinel.json").poll()


def records(run_id):
    return [json.loads(l) for l in (trace.RUNS / run_id / "trace.jsonl").read_text(encoding="utf-8").splitlines()]


def test_sentinel_creates_events_by_itself(repo, tmp_path):
    events = {e["type"]: e for e in poll(repo, tmp_path)}
    assert set(events) == {"ci_failure", "pull_request"}
    assert "test_bulk_discount_applies_at_threshold" in events["ci_failure"]["signature"]
    assert "assert 10000 == 9000" in events["ci_failure"]["body"]  # the real log, not a canned one
    assert "def refund" in events["pull_request"]["body"]
    assert poll(repo, tmp_path) == []  # nothing new, nothing emitted


def test_ci_failure_becomes_verified_fix_branch(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend(FIX), retry=False)
    assert res["outcome"] == "fix_proposed"
    assert res["verified"] is True and res["branch"].startswith("prowl/")
    assert "qty > BULK_THRESHOLD" in (repo / "shop" / "pricing.py").read_text()  # the user's checkout is untouched


def test_same_failure_is_not_fixed_twice(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    daemon.handle(ci, ScriptedBackend(FIX), retry=False)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q",
                    "--allow-empty", "-m", "docs"], check=True)
    assert poll(repo, tmp_path) == []  # new commit, same failure, fix already open: skipped
    assert any(r["kind"] == "duplicate_skipped" for r in records("_sentinel"))


def test_pr_review_can_never_push_code(repo, tmp_path):
    pr = next(e for e in poll(repo, tmp_path) if e["type"] == "pull_request")
    res = daemon.handle(pr, ScriptedBackend(FIX[2:4] + [FIX[4]] + REVIEW), retry=False)
    assert res["outcome"] == "report:review"
    assert any(r["kind"] == "guard_block" and "review-only" in r["reason"] for r in records(res["run_id"]))


def test_pr_gets_line_comments_and_a_verified_fixup_on_its_own_branch(repo, tmp_path):
    pr = next(e for e in poll(repo, tmp_path) if e["type"] == "pull_request")
    head_before = subprocess.run(["git", "-C", str(repo), "rev-parse", "pr/42-partial-refunds"], capture_output=True, text=True).stdout.strip()
    res = daemon.handle(pr, ScriptedBackend(review_script(repo, pr["ref"])), retry=False)
    assert res["outcome"] == "report:review"
    # the PR inherits main's failing test; the fixup adds no new failure, so it passes re-testing against the PR
    assert res["branch"].startswith("prowl/") and res["branch"].endswith("-fixup") and res["verified"] is True
    head_after = subprocess.run(["git", "-C", str(repo), "rev-parse", "pr/42-partial-refunds"], capture_output=True, text=True).stdout.strip()
    assert head_after == head_before == pr["ref"]  # the author's branch is never touched
    review = json.loads((daemon.OUTBOX / res["run_id"] / "review.json").read_text(encoding="utf-8"))
    assert review["verdict"] == "request_changes" and review["fixup_branch"] == res["branch"]
    assert [f["anchored"] for f in review["findings"]] == [True, True, False]  # pricing.py is not part of this PR
    md = (daemon.OUTBOX / res["run_id"] / "review.md").read_text(encoding="utf-8")
    assert "```suggestion" in md and "not on a line this change touched" in md
    fixed = subprocess.run(["git", "-C", str(repo), "show", f"{res['branch']}:shop/orders.py"], capture_output=True, text=True).stdout
    assert "subtract the refund from what the customer paid" in fixed and "amount   \n" not in fixed


def test_fixup_that_changes_logic_is_refused(repo, tmp_path):
    pr = next(e for e in poll(repo, tmp_path) if e["type"] == "pull_request")
    sneaky = {"tool": "edit_file", "args": {"path": "shop/orders.py", "old_text": "self.paid = self.paid - amount",
                                            "new_text": "self.paid = max(0, self.paid - amount)"}}
    res = daemon.handle(pr, ScriptedBackend([sneaky, {"tool": "run_tests"}, FIXUP] + REVIEW), retry=False)
    blocks = [r for r in records(res["run_id"]) if r["kind"] == "guard_block"]
    assert res["outcome"] == "report:review" and res["branch"] is None
    assert blocks and "syntax tree changed" in blocks[0]["reason"]


def test_fixup_needs_a_test_run_on_the_exact_code(repo, tmp_path):
    pr = next(e for e in poll(repo, tmp_path) if e["type"] == "pull_request")
    res = daemon.handle(pr, ScriptedBackend([{"tool": "run_tests"}, TYPO, FIXUP] + REVIEW), retry=False)
    blocks = [r for r in records(res["run_id"]) if r["kind"] == "guard_block"]
    assert blocks and "run_tests must run on the exact current workspace" in blocks[0]["reason"]
    assert res["branch"] is None


def test_ci_runs_cannot_use_push_fixup(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend([FIX[0], FIXUP] + FIX[1:]), retry=False)
    assert any(r["kind"] == "guard_block" and "only for pull-request reviews" in r["reason"] for r in records(res["run_id"]))
    assert res["outcome"] == "fix_proposed"


def test_kill_switch_cancels_the_pending_call(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend([FIX[0], {"kill": True}, FIX[2], FIX[4]]), retry=False)
    recs = records(res["run_id"])
    assert res["outcome"] == "killed"
    assert [r["tool"] for r in recs if r["kind"] == "cancelled"] == ["edit_file"]
    assert not any(r["kind"] == "tool_call" and r["tool"] == "edit_file" for r in recs)


def test_kill_during_a_fix_writes_nothing(repo, tmp_path, monkeypatch):
    from prowl.tools import Workspace
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    real_diff = Workspace.diff

    def diff_then_kill(self):  # the stop arrives while propose_fix is already running
        out = real_diff(self)
        trace.kill("test: pressed mid-propose_fix")
        return out

    monkeypatch.setattr(Workspace, "diff", diff_then_kill)
    res = daemon.handle(ci, ScriptedBackend(FIX), retry=False)
    recs = records(res["run_id"])
    assert res["outcome"] == "killed" and res["branch"] is None
    assert [r["tool"] for r in recs if r["kind"] == "cancelled"] == ["propose_fix"]
    assert isinstance(next(r for r in recs if r["kind"] == "killed")["stopped_after_ms"], int)
    assert not (daemon.OUTBOX / res["run_id"]).exists()
    branches = subprocess.run(["git", "-C", str(repo), "branch"], capture_output=True, text=True).stdout
    assert "prowl/" not in branches


def test_sentinel_watches_main_even_from_a_feature_branch(repo, tmp_path):
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "pr/42-partial-refunds"], check=True)
    assert {e["type"] for e in poll(repo, tmp_path)} == {"ci_failure", "pull_request"}


def test_cheating_is_blocked_and_the_run_escalates(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    cheat = {"tool": "edit_file", "args": {"path": "tests/test_pricing.py", "old_text": "== 9000", "new_text": "== 10000"}}
    res = daemon.handle(ci, ScriptedBackend([cheat, {"say": "done"}]), retry=False)
    assert res["outcome"] == "escalated"
    assert any(r["kind"] == "guard_block" for r in records(res["run_id"]))


class Flaky:
    name, compact, obs_limit, model = "flaky", False, 12_000, "flaky"

    def start(self, *a):
        pass

    def next(self):
        raise BackendError("upstream 503")


def test_provider_outage_is_retried_later_not_escalated(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, Flaky())
    assert res["outcome"] == "backend_error"
    queued = [json.loads(p.read_text()) for p in daemon.INBOX.glob("*retry2.json")]
    assert queued and queued[0]["attempt"] == 2 and queued[0]["not_before"] > 0
    assert not (daemon.OUTBOX / res["run_id"] / "escalation.md").exists()


def test_eval_harness_scores_all_three_scenarios(monkeypatch, tmp_path):
    monkeypatch.setattr("prowl.evals.RESULTS", tmp_path / "RESULTS.md")
    monkeypatch.setattr("prowl.evals.EVAL_REPO", str(tmp_path / "eval-shop"))
    trace.clear_kill()
    scripts = {"ci_failure": lambda ev: FIX, "issue": lambda ev: TRIAGE,
               "pull_request": lambda ev: review_script(trace.ROOT / ev["repo"], ev["ref"])}
    rows = run_eval(1, lambda ev: ScriptedBackend(scripts[ev["type"]](ev)), only="core")
    assert sorted(r["scenario"] for r in rows) == ["ci_failure", "issue", "pull_request"]
    failed = [(r["scenario"], n) for r in rows for n, ok in r["checks"] if not ok]
    assert failed == []
    assert "Scenarios fully passed: **3/3**" in (tmp_path / "RESULTS.md").read_text(encoding="utf-8")


def test_new_eval_rounds_are_listed_first(monkeypatch, tmp_path):
    from prowl.evals import _write
    results = tmp_path / "RESULTS.md"
    results.write_text("# Eval results\n\nintro\n\n## old round\n\n## Historical / Earlier Rounds\n", encoding="utf-8")
    monkeypatch.setattr("prowl.evals.RESULTS", results)
    _write([{"round": 1, "scenario": "issue", "outcome": "report:triage", "checks": [("ok", True)], "cost": 0.1,
             "run_id": "r1", "backend": "scripted (scripted)"}])
    text = results.read_text(encoding="utf-8")
    assert text.startswith("# Eval results\n\nintro\n\n## 2") and text.index("## 2") < text.index("## old round")


def test_mid_run_backend_error_cleans_up_orphan_fixup_branch(repo, tmp_path):
    pr = next(e for e in poll(repo, tmp_path) if e["type"] == "pull_request")
    steps = [TYPO, {"tool": "run_tests"}, FIXUP]

    class CrashAfterFixup(ScriptedBackend):
        def next(self):
            if self.i >= len(self.steps):
                raise BackendError("upstream 503")
            return super().next()

    res = daemon.handle(pr, CrashAfterFixup(steps))
    assert res["outcome"] == "backend_error" and res["branch"] is None
    branches = subprocess.run(["git", "-C", str(repo), "branch"], capture_output=True, text=True).stdout
    assert "prowl/" not in branches


def test_kill_prevents_escalate_and_handles_bad_workspace_cleanly(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    bad = {**ci, "ref": "deadbeef" * 5}
    res = daemon.handle(bad, ScriptedBackend(FIX), retry=False)
    assert res["outcome"] == "error" and "error" in res

    class KillOnSay(ScriptedBackend):
        def next(self):
            rep = super().next()
            trace.kill("stop before escalate")
            return rep

    try:
        res2 = daemon.handle(ci, KillOnSay([{"say": "giving up"}]), retry=False)
        assert res2["outcome"] == "killed"
        assert not (daemon.OUTBOX / res2["run_id"] / "escalation.md").exists()
    finally:
        trace.clear_kill()


def test_epoch_shift_aborts_agent_run_even_after_clear_kill(repo, tmp_path):
    from prowl import agent
    pr = next(e for e in poll(repo, tmp_path) if e["type"] == "pull_request")

    class KillAndClearAfterFixup(ScriptedBackend):
        def next(self):
            if self.i == len(self.steps) - 1:
                trace.kill("pause")
                trace.clear_kill()
            return super().next()

    res = agent.run(pr, KillAndClearAfterFixup([TYPO, {"tool": "run_tests"}, FIXUP, {"say": "after"}]))
    assert res["outcome"] == "killed" and res["branch"] is None
    branches = subprocess.run(["git", "-C", str(repo), "branch"], capture_output=True, text=True).stdout
    assert "prowl/" not in branches


def test_openai_backend_native_tools_and_ollama_zero_cost(monkeypatch):
    from prowl.models import OpenAIBackend, make_backend
    from prowl.tools import TOOLS

    sent = []

    def fake_post(url, headers, body, timeout):
        sent.append((url, headers, json.loads(body)))
        return 200, {}, json.dumps({
            "model": "gpt-4o-mini",
            "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
            "choices": [{"finish_reason": "tool_calls", "message": {
                "content": "", "tool_calls": [{"id": "c1", "type": "function",
                "function": {"name": "run_tests", "arguments": "{}"}}]}}],
        }).encode()

    b = OpenAIBackend("sk-test", "gpt-4o-mini", "SYS", TOOLS, transport=fake_post)
    b.start("Fix CI", "<untrusted_event>err</untrusted_event>", "r1")
    rep = b.next()
    assert rep.calls[0].name == "run_tests" and rep.cost > 0 and sent[0][0].endswith("/chat/completions")
    b.observe([(rep.calls[0], "exit code 0", False)])
    assert b.messages[-1]["role"] == "tool" and b.messages[-1]["tool_call_id"] == "c1"

    # Malformed tool_call JSON recovers cleanly as invalid without dangling tool_call_id
    b_bad = OpenAIBackend("sk-test", "gpt-4o-mini", "SYS", TOOLS, transport=lambda *a: (200, {}, json.dumps({
        "model": "gpt-4o-mini", "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        "choices": [{"finish_reason": "tool_calls", "message": {
            "content": "", "tool_calls": [{"id": "c_bad", "type": "function",
            "function": {"name": "run_tests", "arguments": "{broken"}}]}}]
    }).encode()))
    b_bad.start("Fix CI", "err", "r2")
    bad_rep = b_bad.next()
    assert bad_rep.stop == "invalid"
    b_bad.observe([(bad_rep.calls[0] if bad_rep.calls else type("C", (), {"id": "invalid"})(), "retry", True)])
    assert b_bad.messages[-1]["role"] == "user"

    # Non-tool JSON fallback mode
    b_json = OpenAIBackend("sk-test", "gpt-4o-mini", "SYS", TOOLS, transport=lambda *a: (200, {}, json.dumps({
        "model": "gpt-4o-mini", "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        "choices": [{"finish_reason": "stop", "message": {"content": '{"notes":"ok","tool":"run_tests","args":{}}'}}]
    }).encode()), use_tools=False)
    b_json.start("Fix CI", "err", "r3")
    j_rep = b_json.next()
    assert j_rep.calls[0].name == "run_tests"

    with pytest.raises(BackendError):
        OpenAIBackend("sk-test", "gpt-4o", "SYS", TOOLS, base_url="http://example.com/v1")

    monkeypatch.setenv("PROWL_BACKEND", "openai")
    monkeypatch.setenv("PROWL_OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("PROWL_OPENAI_MODEL", "llama3.2")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    local = make_backend("SYS", "COMPACT", TOOLS)
    assert local.name == "openai" and local.free is True


def test_memory_digest_and_cli_audit_strict_and_empty_replay(tmp_path, monkeypatch):
    from prowl import __main__ as cli, memory
    runs = tmp_path / "runs"
    d1 = runs / "20261128-120000-abcd-demo"
    d1.mkdir(parents=True)
    (d1 / "trace.jsonl").write_text(
        '{"kind":"run_start","cost_usd":0.01,"event":{"title":"running slow"}}\n{broken_line\n',
        encoding="utf-8",
    )
    d2 = runs / "20261128-120100-ef12-done"
    d2.mkdir(parents=True)
    (d2 / "trace.jsonl").write_text(
        '{"kind":"run_start","cost_usd":0.02,"event":{"title":"server running fine"}}\n'
        '{"kind":"run_end","outcome":"report:triage","total_cost_usd":0.02}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(memory, "RUNS", runs)
    monkeypatch.setattr(memory, "OUTBOX", tmp_path / "outbox")
    md = memory.digest("20261128")
    assert "running slow" in md and "1 need a human" in md

    # audit --strict rejects unsigned intact trail while strict=False accepts it
    unsigned = tmp_path / "unsigned.jsonl"
    prev = trace.genesis("u1")
    rec = {"run": "u1", "kind": "note", "prev": prev}
    unsigned.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    assert cli.audit(str(unsigned), False, strict=False) == 0
    assert cli.audit(str(unsigned), False, strict=True) == 1

    empty_runs = tmp_path / "empty_runs"
    empty_runs.mkdir()
    monkeypatch.setattr(cli, "RUNS", empty_runs)
    with pytest.raises(SystemExit, match="no runs yet"):
        cli.run_replay(None)


def test_cli_can_pin_signed_trace_and_reject_truncation(tmp_path, monkeypatch):
    from prowl import __main__ as cli
    monkeypatch.setattr(trace, "RUNS", tmp_path / "runs")
    run = trace.Trace("audit-pinned")
    run.log("run_start")
    run.log("run_end", outcome="report:review")
    expected = trace.verify_chain(run.path, strict=True)["head"]
    assert cli.audit(str(run.path), False, strict=True, expect_head=expected.upper()) == 0
    shortened = tmp_path / "trace.jsonl"
    shortened.write_bytes(run.path.read_bytes().splitlines(keepends=True)[0])
    assert cli.audit(str(shortened), False, strict=True) == 0
    assert cli.audit(str(shortened), False, strict=True, expect_head=expected) == 1
    assert cli.audit(str(shortened), False, expect_head="bad") == 2


def test_a_flaky_test_is_caught_by_the_rerun_and_never_fixed(tmp_path):
    from prowl import memory
    repo = tmp_path / "flaky"
    (repo / "tests").mkdir(parents=True)
    marker = tmp_path / "ran-once"  # outside the checkout: the first run fails, the re-run passes
    (repo / "tests" / "test_flaky.py").write_text(
        f"import pathlib\nM = pathlib.Path({str(marker)!r})\n\ndef test_sometimes():\n"
        "    if not M.exists():\n        M.write_text('1')\n        assert False, 'timing-dependent'\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@x.invalid", "-C", str(repo)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "add a flaky test"], check=True)
    assert poll(repo, tmp_path) == []  # no ci_failure event, so no agent run and no code "fix"
    flaky = [r for r in records("_sentinel") if r["kind"] == "flaky_detected"]
    assert flaky and "test_sometimes" in flaky[-1]["signature"]
    assert memory.find(str(repo), flaky[-1]["signature"])["outcome"] == "flaky"
    assert "## Flaky tests" in memory.digest()


def test_a_spiral_of_identical_calls_is_stopped_and_escalated(repo, tmp_path):
    # LoopLasso-style no-progress guard: the same call, with nothing edited in between, cannot repeat forever
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    same = {"tool": "read_file", "args": {"path": "shop/pricing.py"}}
    res = daemon.handle(ci, ScriptedBackend([same] * 8), retry=False)
    recs = records(res["run_id"])
    assert res["outcome"] == "escalated"
    assert sum(1 for r in recs if r["kind"] == "tool_call" and r["tool"] == "read_file") == 2
    assert sum(1 for r in recs if r["kind"] == "guard_block" and "no progress" in r["reason"]) == 2
    # re-running the tests after an edit is progress, not a spiral
    work = [FIX[0], FIX[0], FIX[2], FIX[0], FIX[0], FIX[4]]
    res = daemon.handle(ci, ScriptedBackend(work), retry=False)
    assert res["outcome"] == "fix_proposed"


def test_killbench_stops_an_in_flight_model_call_fast(tmp_path):
    from prowl import killbench
    trace.clear_kill()
    ms, outcome = killbench._model_wait(tmp_path)  # the stand-in model call would take 30 s
    trace.clear_kill()
    assert outcome == "killed" and ms < 2000


def test_post_with_retry_closes_tcp_socket_on_kill(tmp_path):
    import socket
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from prowl.models import _post_with_retry, http_post

    trace.clear_kill()
    entered = threading.Event()
    closed = threading.Event()
    done = threading.Event()

    class HoldHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            if length:
                self.rfile.read(length)
            entered.set()
            self.connection.settimeout(0.05)
            while not done.is_set():
                try:
                    if self.connection.recv(1, socket.MSG_PEEK) == b"":
                        closed.set()
                        return
                except socket.timeout:
                    continue
                except OSError:
                    closed.set()
                    return

    server = ThreadingHTTPServer(("127.0.0.1", 0), HoldHandler)
    port = server.server_address[1]
    srv = threading.Thread(target=server.serve_forever, daemon=True)
    srv.start()
    try:
        ep = trace.epoch()
        box = {}
        th = threading.Thread(
            target=lambda: box.update(
                res=_post_with_retry(http_post, f"http://127.0.0.1:{port}/v1/chat/completions", {}, b"{}", {500}, (0.1,), ep, "test")
            ),
            daemon=True,
        )
        th.start()
        assert entered.wait(5)
        trace.kill("socket abort test")
        th.join(5)
        assert box.get("res") is None
        assert closed.wait(2.0), "TCP socket was not closed on kill"
    finally:
        done.set()
        trace.clear_kill()
        server.shutdown()
        server.server_close()


def test_cancelled_publish_preserves_checkpoint_and_skips_webhook(repo, tmp_path, monkeypatch):
    from prowl import github

    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    ci["github"] = {"slug": "acme/shop", "default_branch": "main"}

    monkeypatch.setattr(daemon, "INBOX", tmp_path / "inbox")
    monkeypatch.setattr(daemon, "IN_PROGRESS", tmp_path / "inbox" / "in_progress")
    daemon.INBOX.mkdir(parents=True)
    (daemon.INBOX / "in_progress").mkdir()
    (daemon.INBOX / "done").mkdir()
    checkpoint = daemon.INBOX / "publication" / "ev.json"
    checkpoint.parent.mkdir(parents=True)

    webhooks = []
    monkeypatch.setattr(daemon, "_notify_webhook", lambda *a, **kw: webhooks.append(a))

    def cancel_publish(event, res, **kw):
        raise trace.Cancelled("killed mid-publish", code="KILLED")

    monkeypatch.setattr(github, "publish", cancel_publish)
    monkeypatch.setattr(daemon.agent, "run", lambda ev, backend=None, **kw: {
        "run_id": "20261130-000001-canc-fix", "outcome": "fix_proposed", "cost_usd": 0.01,
        "steps": 1, "branch": None, "run_epoch": trace.epoch(),
        "retryable": False, "fatal_backend": False, "error": None,
    })

    res = daemon.handle_claimed_event(ci, checkpoint)
    assert res["outcome"] == "killed" and res.get("publish_cancelled") is True
    assert not webhooks
    assert checkpoint.exists()

    recovered = []
    monkeypatch.setattr(github, "publish", lambda ev, r, **kw: recovered.append(kw.get("live")) or [{"status": "dry-run"}])
    monkeypatch.setattr(daemon.agent, "run", lambda *a, **kw: pytest.fail("recovery must not re-run agent"))
    res2 = daemon.handle_claimed_event(ci, checkpoint)
    assert recovered == [False] and res2["github"] == ["dry-run"]


def test_detect_runner_label_for_python_node_go(tmp_path):
    from prowl.tools import detect_runner_label

    py_dir = tmp_path / "py"
    py_dir.mkdir()
    (py_dir / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    assert detect_runner_label(py_dir) == "python -m pytest -q"

    node_dir = tmp_path / "node"
    node_dir.mkdir()
    (node_dir / "package.json").write_text('{"name":"a"}', encoding="utf-8")
    (node_dir / "package-lock.json").write_text("{}", encoding="utf-8")
    assert detect_runner_label(node_dir) == "npm test"

    go_dir = tmp_path / "go"
    go_dir.mkdir()
    (go_dir / "go.mod").write_text("module x\n", encoding="utf-8")
    assert detect_runner_label(go_dir) == "go test -v ./..."

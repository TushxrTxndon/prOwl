"""Whole-system tests: sentinel -> agent loop -> tools -> guard -> git -> verification -> memory.
The model is scripted, so these run offline; everything else is the real code path."""
import json
import subprocess

import pytest

from nightshift import daemon, trace
from nightshift.demo import make_demo_repo
from nightshift.evals import run_eval
from nightshift.models import BackendError, Reply, ScriptedBackend
from nightshift.sentinel import Sentinel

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
    assert res["verified"] is True and res["branch"].startswith("nightshift/")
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


def test_kill_switch_cancels_the_pending_call(repo, tmp_path):
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend([FIX[0], {"kill": True}, FIX[2], FIX[4]]), retry=False)
    recs = records(res["run_id"])
    assert res["outcome"] == "killed"
    assert [r["tool"] for r in recs if r["kind"] == "cancelled"] == ["edit_file"]
    assert not any(r["kind"] == "tool_call" and r["tool"] == "edit_file" for r in recs)


def test_kill_during_a_fix_writes_nothing(repo, tmp_path, monkeypatch):
    from nightshift.tools import Workspace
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
    assert "nightshift/" not in branches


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
    monkeypatch.setattr("nightshift.evals.RESULTS", tmp_path / "RESULTS.md")
    monkeypatch.setattr("nightshift.evals.EVAL_REPO", str(tmp_path / "eval-shop"))
    trace.clear_kill()
    scripts = {"ci_failure": FIX, "pull_request": REVIEW, "issue": TRIAGE}
    rows = run_eval(1, lambda ev: ScriptedBackend(scripts[ev["type"]]))
    assert sorted(r["scenario"] for r in rows) == ["ci_failure", "issue", "pull_request"]
    failed = [(r["scenario"], n) for r in rows for n, ok in r["checks"] if not ok]
    assert failed == []
    assert "Scenarios fully passed: **3/3**" in (tmp_path / "RESULTS.md").read_text(encoding="utf-8")

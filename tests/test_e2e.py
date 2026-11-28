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
    rows = run_eval(1, lambda ev: ScriptedBackend(scripts[ev["type"]](ev)))
    assert sorted(r["scenario"] for r in rows) == ["ci_failure", "issue", "pull_request"]
    failed = [(r["scenario"], n) for r in rows for n, ok in r["checks"] if not ok]
    assert failed == []
    assert "Scenarios fully passed: **3/3**" in (tmp_path / "RESULTS.md").read_text(encoding="utf-8")

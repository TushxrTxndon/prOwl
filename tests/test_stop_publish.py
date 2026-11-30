"""Stop landing after the agent finished but before its draft PR reached GitHub.

Found by `python -m prowl stopsweep`: such a run was recorded as "fix proposed", so the watcher's duplicate rule
skipped the commit for good and no PR was ever opened. A run stopped before its draft PR is delivered must be
recorded as stopped (so Resume retries it) and must not leave an unpushed branch behind. A run whose draft PR was
already delivered keeps its record, so the retry does not open a second PR.
"""
import json
import subprocess

import pytest

from prowl import daemon, github, memory, trace
from prowl.demo import make_demo_repo
from prowl.models import ScriptedBackend
from prowl.sentinel import git
from prowl.tools import OUTBOX

SIG = "tests/test_pricing.py::test_bulk_discount"
SCRIPT = [
    {"tool": "edit_file", "args": {"path": "shop/pricing.py", "old_text": "qty > BULK_THRESHOLD", "new_text": "qty >= BULK_THRESHOLD"}},
    {"tool": "run_tests"},
    {"tool": "propose_fix", "args": {"title": "Fix bulk threshold", "explanation": "10 or more items get the discount."}},
]


@pytest.fixture
def case(tmp_path, monkeypatch):
    repo = tmp_path / "shop"
    make_demo_repo(repo)
    event = {"type": "ci_failure", "repo": str(repo), "title": "Tests fail on main", "signature": SIG,
             "body": "test_bulk_discount fails", "ref": git(repo, "rev-parse", "HEAD"),
             "github": {"slug": "demo/sandbox", "default_branch": "main"}}
    monkeypatch.setattr(daemon, "verify_branch", lambda *a, **k: (True, "9 passed"))
    real_run = daemon.agent.run  # GitHub events require Docker for tests; CI uses the host sandbox, like the kill drill
    monkeypatch.setattr(daemon.agent, "run", lambda ev, *a, **k: real_run({x: y for x, y in ev.items() if x != "github"}, *a, **k))
    trace.clear_kill()
    yield repo, event
    trace.clear_kill()


def branches(repo):
    return [b for b in git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/prowl/").split() if b]


def fake_publish(push_done: bool, pr_done: bool):
    def publish(event, res, **kw):
        acts = [{"do": "push", "branch": res["branch"], "what": "push", "status": "done" if push_done else "cancelled: stop"},
                {"do": "post", "path": "repos/demo/sandbox/pulls", "what": "open a draft PR",
                 "status": "done" if pr_done else "cancelled: stop"}]
        box = OUTBOX / res["run_id"]
        box.mkdir(parents=True, exist_ok=True)
        (box / "github.json").write_text(json.dumps(acts))
        trace.kill("test: stop during publishing")
        return acts
    return publish


def test_stop_after_verification_is_retried_and_leaves_no_branch(case, monkeypatch):
    repo, event = case

    def verified_then_stopped(*a, **k):
        trace.kill("test: stop right after the clean re-test")
        return True, "9 passed"
    monkeypatch.setattr(daemon, "verify_branch", verified_then_stopped)
    monkeypatch.setattr(github, "publish", lambda *a, **k: pytest.fail("published after Stop"))
    res = daemon.handle(event, ScriptedBackend(list(SCRIPT)), retry=False)
    assert res["outcome"] == "killed"
    assert branches(repo) == []
    assert memory.find(str(repo), SIG)["outcome"] == "killed"   # the watcher will retry this commit after Resume


def test_stop_after_push_before_pr_is_retried(case, monkeypatch):
    repo, event = case
    monkeypatch.setattr(github, "publish", fake_publish(push_done=True, pr_done=False))
    res = daemon.handle(event, ScriptedBackend(list(SCRIPT)), retry=False)
    assert res["outcome"] == "killed"
    assert len(branches(repo)) == 1                            # it was pushed, so it is kept, not silently dropped
    assert memory.find(str(repo), SIG)["outcome"] == "killed"


def test_stop_before_push_removes_the_unpushed_branch(case, monkeypatch):
    repo, event = case
    monkeypatch.setattr(github, "publish", fake_publish(push_done=False, pr_done=False))
    res = daemon.handle(event, ScriptedBackend(list(SCRIPT)), retry=False)
    assert res["outcome"] == "killed"
    assert branches(repo) == []


def test_stop_after_the_pr_was_delivered_keeps_the_record(case, monkeypatch):
    repo, event = case
    monkeypatch.setattr(github, "publish", fake_publish(push_done=True, pr_done=True))
    res = daemon.handle(event, ScriptedBackend(list(SCRIPT)), retry=False)
    assert res["outcome"] == "fix_proposed"                     # the duplicate rule then skips the commit: one PR
    assert memory.find(str(repo), SIG)["outcome"] == "fix_proposed"
    assert len(branches(repo)) == 1

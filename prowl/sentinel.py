"""Autonomous triggers. Watches git repos and creates the events itself, so nobody has to write them:

- a new commit on the base branch -> run the tests at that commit -> on failure, a ci_failure event with the real log
- a new or updated branch          -> a pull_request event with the real commits and diff
- a fix branch prOwl made     -> re-tested in a clean checkout (independent verification)
"""
import hashlib
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from . import github, memory
from .tools import GIT, KEY_LINE, checkout, failed_tests, run_pytest, sandbox
from .trace import ROOT, RUNS, Trace, _atomic_write, killed

STATE = RUNS / "sentinel_state.json"
LOCK_EXCLUDES = [":(exclude)*.lock", ":(exclude)*-lock.json", ":(exclude)package-lock.json", ":(exclude)pnpm-lock.yaml", ":(exclude)go.sum"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          encoding="utf-8", errors="replace").stdout.strip()


def is_ancestor(repo: Path, a: str, b: str) -> bool:
    return subprocess.run([*GIT, "-C", str(repo), "merge-base", "--is-ancestor", a, b], capture_output=True).returncode == 0


def test_at(repo: Path, ref: str) -> tuple[int | None, str]:
    dst = RUNS / "_checks" / f"check-{uuid.uuid4().hex[:8]}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    checkout(repo, ref, dst)
    try:
        return run_pytest(dst)
    finally:
        shutil.rmtree(dst, ignore_errors=True)


def signature(out: str) -> str:
    """Which tests failed: the fingerprint used to avoid fixing the same failure twice."""
    failed = sorted(failed_tests(out))
    if failed:
        return ",".join(failed)
    lines = [re.sub(r"0x[0-9a-f]+", "0x#", l.strip()) for l in out.splitlines() if KEY_LINE.search(l)]
    if not lines:
        if not out.strip():
            return "empty-failure"
        return "failure-" + hashlib.sha256(out[-1000:].encode("utf-8", "replace")).hexdigest()[:12]
    return "failure-" + hashlib.sha256("\n".join(lines[-10:]).encode("utf-8", "replace")).hexdigest()[:12]


def verify_branch(repo: Path, branch: str, baseline: str | None = None) -> tuple[bool | None, str]:
    """Re-run the suite on a committed branch in a clean checkout. True/False: it passed/failed. None: the kill switch
    or an unusable sandbox stopped it, so nothing is known yet. A fix must pass outright; a PR fixup (baseline = the
    PR's commit) passes when it adds no failure the PR did not already have."""
    code, out = test_at(repo, branch)
    if not_a_result(code, out):
        return None, out
    if code == 0 or baseline is None or code is None:  # code None here: a timeout, which is a real failure
        return code == 0, out[-1500:]
    failed = failed_tests(out)
    base_code, base_out = test_at(repo, baseline)
    if not_a_result(base_code, base_out):
        return None, base_out
    base_failed = failed_tests(base_out)
    ok = base_code not in (None, 0) and bool(failed) and failed <= base_failed
    note = (f"\n[verification: no new failures; the same {len(failed)} test(s) fail on the PR's own commit]" if ok
            else "\n[verification: this branch fails tests that pass on the PR's own commit]")
    return ok, out[-1400:] + note


def not_a_result(code: int | None, out: str) -> bool:
    """Stopped by the kill switch or the sandbox was down: the tests never ran, so they neither passed nor failed.
    (A timeout is a result: a suite that hangs is broken.)"""
    return code is None and not out.startswith("tests timed out")


def base_branch(repo: Path) -> str:
    """main or master when they exist; watching whatever happens to be checked out could treat a feature branch as CI."""
    for name in ("main", "master"):
        if subprocess.run([*GIT, "-C", str(repo), "rev-parse", "--verify", "-q", f"refs/heads/{name}"],
                          capture_output=True).returncode == 0:
            return name
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD")


def branch_open(repo: Path, branch: str | None, base: str) -> bool:
    if not branch:
        return False
    try:
        git(repo, "rev-parse", "--verify", branch)
    except subprocess.CalledProcessError:
        return False
    return not is_ancestor(repo, branch, base)


class Sentinel:
    def __init__(self, repos: list[str], state_file: Path = STATE):
        self.repos, self.state_file = repos, state_file
        self.trace = Trace("_sentinel")
        self.last_untested = None
        try:
            self.state = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}

    def _save(self) -> None:
        _atomic_write(self.state_file, json.dumps(self.state, indent=1))

    def poll(self) -> list[dict]:
        events = []
        for rel in self.repos:
            if killed():
                break
            repo = ROOT / rel
            if not (repo / ".git").exists():
                continue
            try:
                st = self.state.setdefault(rel, {"base": base_branch(repo), "tested": None, "branches": {}})
                self._save()
                events += self._check_base(rel, repo, st)
                events += self._check_branches(rel, repo, st)
            except (subprocess.SubprocessError, OSError) as e:
                self.trace.log("sentinel_error", repo=rel, error=str(e)[:300])
        return events

    def _check_base(self, rel: str, repo: Path, st: dict) -> list[dict]:
        base = st["base"]
        head = git(repo, "rev-parse", base)
        if head == st["tested"]:
            return []
        code, out = test_at(repo, head)
        if not_a_result(code, out):  # not tested; try again on the next poll (or after resume)
            if out != self.last_untested and not killed():
                self.trace.log("base_untested", repo=rel, reason=out[:300])  # once, not every poll
            self.last_untested = out
            return []
        st["tested"] = head
        self._save()
        subject = git(repo, "log", "-1", "--format=%h %s", head)
        self.trace.log("base_tested", repo=rel, commit=subject, exit_code=code, sandbox=sandbox())
        if code == 0:
            return []
        sig = signature(out)
        prev = memory.find(rel, sig)
        if prev and prev.get("outcome") == "fix_proposed" and branch_open(repo, prev.get("branch"), base):
            self.trace.log("duplicate_skipped", repo=rel, signature=sig, open_fix=prev["branch"])
            return []
        self.trace.log("ci_failure_detected", repo=rel, signature=sig)
        event = {"type": "ci_failure", "repo": rel, "ref": head, "signature": sig, "source": f"sentinel:{head[:10]}",
                 "title": f"Tests fail on {base} at {subject[:60]}",
                 "body": f"Commit {subject}\nCommand: python -m pytest -q\nExit code: {code}\n\n{out[-8000:]}"}
        return [github.annotate(rel, None, event)]

    def _check_branches(self, rel: str, repo: Path, st: dict) -> list[dict]:
        base, events = st["base"], []
        gh_prs = github._load().get(rel, {}).get("prs", {})
        for line in git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads").splitlines():
            if killed():
                break
            name, sha = line.rsplit(" ", 1)
            if name == base or name.startswith("prowl/") or st["branches"].get(name) == sha:
                continue
            st["branches"][name] = sha
            self._save()
            diff_base = base
            pr_base = (gh_prs.get(name) or {}).get("base_ref")
            if pr_base and pr_base != base:
                for cand in (f"origin/{pr_base}", pr_base):
                    if subprocess.run([*GIT, "-C", str(repo), "rev-parse", "--verify", "-q", cand], capture_output=True).returncode == 0:
                        diff_base = cand
                        break
            if is_ancestor(repo, sha, diff_base):
                continue  # already merged: nothing to review
            commits = git(repo, "log", "--format=%h %s%n%b", f"{diff_base}..{sha}")
            diff = git(repo, "diff", f"{diff_base}...{sha}", "--", ".", *LOCK_EXCLUDES)
            merge_base = git(repo, "merge-base", diff_base, sha)
            first = commits.splitlines()[0] if commits else name
            first = first.split(" ", 1)[1] if " " in first else first  # drop the short hash
            self.trace.log("branch_detected", repo=rel, branch=name, commit=first[:80])
            events.append(github.annotate(rel, name, {
                "type": "pull_request", "repo": rel, "ref": sha, "base": merge_base, "source": f"branch:{name}",
                "title": f"Review {name}: {first[:62]}",
                "body": f"Branch {name} -> {diff_base}\n\nCommits:\n{commits}\n\n```diff\n{diff[:15000]}\n```"}))
        return events

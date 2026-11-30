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

from . import github, memory, review
from .tools import GIT, KEY_LINE, _extract_trusted_lockfiles, checkout, detect_runner_label, failed_tests, run_pytest, sandbox
from .trace import ROOT, RUNS, Trace, _atomic_write, killed

STATE = RUNS / "sentinel_state.json"


def git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          encoding="utf-8", errors="replace").stdout.strip()


def is_ancestor(repo: Path, a: str, b: str) -> bool:
    return subprocess.run([*GIT, "-C", str(repo), "merge-base", "--is-ancestor", a, b], capture_output=True).returncode == 0


def branch_event(rel: str, branch: str, target: str, head: str, merge_base: str) -> dict:
    repo = ROOT / rel
    commits = review.redact_credentials(git(repo, "log", "-n", "20", "--format=%h %s%n%b", f"{merge_base}..{head}"))
    changes = review.changes(repo, merge_base, head)
    paths = [c.path for c in changes if not c.omission and c.added + c.deleted <= 2000][:30]
    preview = review.redact_credentials(review.patch(repo, merge_base, head, paths))[:15000]
    first = commits.splitlines()[0].partition(" ")[2] if commits else branch
    return {
        "type": "pull_request", "repo": rel, "ref": head, "base": merge_base, "source": f"branch:{branch}",
        "title": f"Review {branch}: {first[:62]}",
        "body": f"Branch {branch} -> {target}\nChanged files: {len(changes)}. Use review_changes for all paths.\n"
                f"\nCommits:\n{commits[:4000]}\n\nDiff preview:\n```diff\n{preview}\n```",
    }


def test_at(repo: Path, ref: str, *, require_docker: bool = False,
            trusted_ref: str | None = None, run_epoch: int | None = None) -> tuple[int | None, str]:
    dst = RUNS / "_checks" / f"check-{uuid.uuid4().hex[:8]}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    checkout(repo, ref, dst)
    deps = dst.with_name(f"{dst.name}-deps")
    try:
        trusted = _extract_trusted_lockfiles(repo, trusted_ref, deps) if trusted_ref else None
        return run_pytest(dst, run_epoch=run_epoch, untrusted=bool(trusted_ref), trusted_base=trusted,
                          require_docker=require_docker)
    finally:
        shutil.rmtree(dst, ignore_errors=True)
        shutil.rmtree(deps, ignore_errors=True)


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


def verify_branch(repo: Path, branch: str, baseline: str | None = None, *, require_docker: bool = False,
                  trusted_ref: str | None = None, run_epoch: int | None = None) -> tuple[bool | None, str]:
    """Re-run the suite on a committed branch in a clean checkout. True/False: it passed/failed. None: the kill switch
    or an unusable sandbox stopped it, so nothing is known yet. A fix must pass outright; a PR fixup (baseline = the
    PR's commit) passes when it adds no failure the PR did not already have."""
    options = {"require_docker": require_docker, "trusted_ref": trusted_ref, "run_epoch": run_epoch}
    code, out = test_at(repo, branch, **options)
    if not_a_result(code, out):
        return None, out
    if code == 0 or baseline is None or code is None:  # code None here: a timeout, which is a real failure
        return code == 0, out[-1500:]
    failed = failed_tests(out)
    base_code, base_out = test_at(repo, baseline, **options)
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
    def __init__(self, repos: list[str], state_file: Path = STATE, pr_only: bool = False, deliver=None):
        self.repos, self.state_file = repos, state_file
        self.pr_only = pr_only
        self.deliver = deliver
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
                previous = self.state.get(rel)
                st = ({**previous, "branches": dict(previous["branches"])} if previous else
                      {"base": base_branch(repo), "tested": None, "branches": {}})
                default = github._load().get(rel, {}).get("default")
                if default and st["base"] != default:
                    st.update(base=default, tested=None)
                found = self._check_base(rel, repo, st) if not self.pr_only else []
                found += self._check_branches(rel, repo, st)
                if self.deliver:
                    for event in found:
                        self.deliver(event)
                if st != previous:
                    self.state[rel] = st
                    try:
                        self._save()
                    except OSError:
                        if previous is None:
                            self.state.pop(rel)
                        else:
                            self.state[rel] = previous
                        raise
                events += found
            except (subprocess.SubprocessError, OSError) as e:
                self.trace.log("sentinel_error", repo=rel, error=str(e)[:300])
        return events

    def _check_base(self, rel: str, repo: Path, st: dict) -> list[dict]:
        base = st["base"]
        head = git(repo, "rev-parse", base)
        if head == st["tested"]:
            return []
        mirror = github._load().get(rel)
        code, out = test_at(repo, head, require_docker=bool(mirror), trusted_ref=head if mirror else None)
        if not_a_result(code, out):  # not tested; try again on the next poll (or after resume)
            if out != self.last_untested and not killed():
                self.trace.log("base_untested", repo=rel, reason=out[:300])  # once, not every poll
            self.last_untested = out
            return []
        code2 = code
        if code != 0:
            # a failure is real only if it repeats on the same commit: a flaky test must not get a code "fix"
            code2, out2 = test_at(repo, head, require_docker=bool(mirror), trusted_ref=head if mirror else None)
            if not_a_result(code2, out2):  # stopped, or the sandbox went down mid re-run: check this commit later
                return []
        st["tested"] = head
        if code == 5 and re.search(r"no tests ran", out, re.I):
            self.trace.log("base_untested", repo=rel, reason="pytest collected no tests")
            return []
        subject = git(repo, "log", "-1", "--format=%h %s", head)
        self.trace.log("base_tested", repo=rel, commit=subject, exit_code=code, sandbox=sandbox())
        if code == 0:
            return []
        sig = signature(out)
        if code2 == 0:
            self.trace.log("flaky_detected", repo=rel, commit=subject, signature=sig)
            memory.record(rel, title=f"Flaky: {sig} failed, then passed on a re-run of {subject[:60]}", type="ci_failure",
                          signature=sig, run_id=f"sentinel-{head[:10]}", outcome="flaky", cost=0.0)
            return []
        prev = memory.find(rel, sig)
        if prev and prev.get("outcome") == "fix_proposed" and branch_open(repo, prev.get("branch"), base):
            self.trace.log("duplicate_skipped", repo=rel, signature=sig, open_fix=prev["branch"])
            return []
        self.trace.log("ci_failure_detected", repo=rel, signature=sig)
        event = {"type": "ci_failure", "repo": rel, "ref": head, "signature": sig, "source": f"sentinel:{head[:10]}",
                 "title": f"Tests fail on {base} at {subject[:60]}",
                 "body": f"Commit {subject}\nCommand: {detect_runner_label(repo)}\nExit code: {code} (it failed again on a re-run, "
                         f"so it is not a flaky test)\n\n{out[-8000:]}"}
        return [github.annotate(rel, None, event)]

    def _check_branches(self, rel: str, repo: Path, st: dict) -> list[dict]:
        base, events = st["base"], []
        mirror = github._load().get(rel)
        gh_prs = mirror.get("prs", {}) if mirror else {}
        branches = dict(line.rsplit(" ", 1) for line in
                        git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads").splitlines())
        for name, sha in branches.items():
            if killed():
                break
            if name == base or name.startswith("prowl/") or (mirror and name not in gh_prs):
                continue
            pr = gh_prs.get(name)
            if pr and pr["head_sha"] != sha:
                continue  # GitHub's API and git fetch saw different heads; retry on the next sync
            diff_base = f"refs/remotes/origin/{pr['base_ref']}" if pr else f"refs/heads/{base}"
            try:
                base_tip = git(repo, "rev-parse", "--verify", diff_base)
                merge_base = git(repo, "merge-base", base_tip, sha)
            except subprocess.CalledProcessError:
                self.trace.log("base_unavailable", repo=rel, branch=name, base=diff_base)
                continue
            revision = {"head": sha, "base": diff_base, "merge_base": merge_base}
            previous = st["branches"].get(name)
            if previous in (revision, sha) or merge_base == sha:
                st["branches"][name] = revision   # migrate older state without repeating the last review
                continue
            st["branches"][name] = revision
            event = branch_event(rel, name, diff_base, sha, merge_base)
            self.trace.log("branch_detected", repo=rel, branch=name, commit=event["title"].removeprefix(f"Review {name}: "))
            event = github.annotate(rel, name, event)
            if event.get("github", {}).get("pr"):
                event["github"]["base_tip"] = base_tip
            events.append(event)
        st["branches"] = {name: rev for name, rev in st["branches"].items() if name in branches and (not mirror or name in gh_prs)}
        return events

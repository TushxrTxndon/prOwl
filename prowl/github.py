"""GitHub as a source of work and a place to post results.

Inbound (`watch --github owner/name`): prOwl keeps its own mirror of the repo under sandbox/gh/. Every
SYNC_EVERY_S it fast-forwards the default branch, fetches open pull requests as local branches `pr/<n>`,
checks failed GitHub Actions runs on the default branch, and picks up new issues.

Outbound (publish()): after a run, what it produced is posted back. **Dry-run unless PROWL_GITHUB_PUBLISH=1**
(`watch --publish`): the planned calls are written to outbox/<run>/github.md and nothing leaves the machine.
Every call passes guard.check_github_call, an explicit allowlist: review a PR (comment or request changes, never
approve), open a draft PR from a prowl/* branch, open an issue, comment on an issue. Branch pushes pass
guard.check_branch. Auth stays with the gh CLI (`gh auth login`); prOwl never sees a token.
"""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from . import guard, review
from .tools import GIT, OUTBOX, _kill_tree
from .trace import ROOT, RUNS, Cancelled, Trace, _atomic_write, _file_lock, assert_live, epoch, killed

STATE = RUNS / "github.json"
MARK = "<!-- prowl -->"  # on everything prOwl posts, so it never triages its own issues
SLUG = guard.SLUG_RE
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
SYNC_EVERY_S = 30
MAX_NEW_ISSUES = 5
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# `gh run view --log-failed` starts every line with "job<TAB>step<TAB>timestamp "; without stripping it, the
# failing-test pattern (anchored at line start) never matches and the same failure gets a second signature
LOG_PREFIX_RE = re.compile(r"^[^\t\n]*\t[^\t\n]*\t\d{4}-\d\d-\d\dT[\d:.]+Z ?", re.M)
CRED = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]  # git auth via gh, no token here
_PUBLISH_LOCK = threading.Lock()  # deliberately independent of the kill switch and signed trace locks


class GitHubError(Exception):
    def __init__(self, message: str, http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


class StaleReview(GitHubError):
    pass


class ReviewPreflightError(GitHubError):
    """Current snapshot could not be confirmed before issuing a GitHub write."""


class ApprovalChanged(GitHubError):
    """The generated actions no longer match the staged approval."""


def _command(cmd: list[str], timeout: int, data: str | None = None,
             run_epoch: int | None = None) -> subprocess.CompletedProcess:
    active_epoch = epoch() if run_epoch is None else run_epoch
    assert_live(active_epoch, "GitHub transport")
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                          **options) as proc:
        deadline = time.monotonic() + timeout
        try:
            while True:
                assert_live(active_epoch, "GitHub transport")
                try:
                    stdout, stderr = proc.communicate(data, timeout=0.05)
                    assert_live(active_epoch, "GitHub transport")
                    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    data = None  # communicate retains the buffered input and output after a timeout
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(cmd, timeout) from None
        except BaseException:
            if proc.poll() is None:
                _kill_tree(proc)
                if proc.poll() is None:
                    proc.kill()
            raise


def gh_cli(args: list[str], payload: dict | None = None, *, run_epoch: int | None = None) -> str:
    try:
        r = _command(["gh", *args], 60, data=json.dumps(payload) if payload is not None else None, run_epoch=run_epoch)
    except (OSError, subprocess.SubprocessError) as e:
        raise GitHubError(f"gh CLI not usable: {e}")
    if r.returncode != 0:
        # gh writes the HTTP status to stderr and GitHub's validation details to stdout.
        diagnostic = review.redact_credentials("\n".join(s.strip() for s in (r.stderr, r.stdout) if s.strip()))
        match = re.search(r"\(HTTP (\d{3})\)", r.stderr)
        raise GitHubError(f"gh {' '.join(args[:3])}: {diagnostic[:800]}", int(match[1]) if match else None)
    return r.stdout


def _rate_limit_delay(err: GitHubError) -> float | None:
    msg = str(err).lower()
    if err.http_status == 429 or (err.http_status == 403 and any(k in msg for k in ("rate limit", "retry-after", "x-ratelimit-reset"))):
        if m := re.search(r"retry-after\s*[:=]\s*(\d+(?:\.\d+)?)", msg):
            return min(max(float(m.group(1)), 0.0), 60.0)
        if m := re.search(r"x-ratelimit-reset\s*[:=]\s*(\d+)", msg):
            return min(max(float(m.group(1)) - time.time(), 0.0), 60.0)
        return 1.0
    return None


class GitHub:
    """A thin wrapper over the gh CLI. Tests swap `runner` for a fake."""

    def __init__(self, runner=gh_cli):
        self.runner = runner

    def _call(self, args: list[str], payload: dict | None = None, *, run_epoch: int | None = None) -> str:
        backoff = (1.0, 2.0, 4.0)
        for attempt in range(len(backoff) + 1):
            try:
                if payload is not None:
                    return gh_cli(args, payload, run_epoch=run_epoch) if self.runner is gh_cli else self.runner(args, payload)
                return gh_cli(args, run_epoch=run_epoch) if self.runner is gh_cli else self.runner(args)
            except GitHubError as e:
                delay = _rate_limit_delay(e)
                if delay is None or attempt >= len(backoff):
                    raise
                wait = delay if delay != 1.0 else backoff[attempt]
                deadline = time.monotonic() + wait
                active_epoch = epoch() if run_epoch is None else run_epoch
                while time.monotonic() < deadline:
                    assert_live(active_epoch, "GitHub rate-limit backoff")
                    time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
        raise AssertionError("unreachable")

    def get(self, path: str, *, run_epoch: int | None = None):
        return self._decode(self._call(["api", path], run_epoch=run_epoch))

    @staticmethod
    def _decode(output: str):
        try:
            return json.loads(output or "null")
        except ValueError as e:
            raise GitHubError("GitHub returned a malformed API response") from e

    def pages(self, path: str, per_page: int):
        for page in range(1, 101):
            response = self.get(path if page == 1 else f"{path}&page={page}")
            if not isinstance(response, list):
                raise GitHubError("expected a paginated list")
            yield from response
            if len(response) < per_page:
                return
        raise GitHubError("pagination limit reached")

    def post(self, path: str, payload: dict, *, run_epoch: int | None = None):
        args = ["api", "-X", "POST", path, "--input", "-"]
        return self._decode(self._call(args, payload, run_epoch=run_epoch))

    def failed_runs(self, slug: str, branch: str) -> list[dict]:
        data = self.get(f"repos/{slug}/actions/runs?branch={branch}&status=completed&per_page=20")
        return list((data or {}).get("workflow_runs") or [])

    def failed_run_log(self, slug: str, run_id: int) -> str:
        return self._call(["run", "view", str(run_id), "--repo", slug, "--log-failed"])


def _git(repo: Path | None, *args: str, run_epoch: int | None = None) -> str:
    cmd = [*GIT, *(["-C", str(repo)] if repo else []), *args]
    result = _command(cmd, 300, run_epoch=run_epoch)
    result.check_returncode()
    return result.stdout.strip()


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    _atomic_write(STATE, json.dumps(data, indent=1))


def _update_state(rel: str, updater) -> dict:
    with _file_lock(STATE.with_suffix(".lock")):
        state = _load()
        updated = updater(state.get(rel, {}))
        state[rel] = updated
        _save(state)
        return updated


def mirror_rel(slug: str) -> str:
    return f"sandbox/gh/{slug.replace('/', '__')}"


def publishing() -> bool:
    return os.getenv("PROWL_GITHUB_PUBLISH", "").strip() == "1" and os.getenv("PROWL_BACKEND", "").strip().lower() != "replay"


def requires_approval() -> bool:
    return os.getenv("PROWL_GITHUB_HITL", "").strip() == "1"


def _fit_payload_body(payload: dict, body_text: str, suffix: str = "") -> dict:
    """Ensure json.dumps(payload) fits guard.MAX_OUTBOUND_CHARS while keeping suffix intact."""
    marker = "\n\n... [truncated to fit GitHub limit]\n"
    candidate = {**payload, "body": body_text + suffix}
    if len(json.dumps(candidate)) <= guard.MAX_OUTBOUND_CHARS:
        return candidate
    lo, hi = 0, len(body_text)
    best = marker.strip() + suffix
    while lo <= hi:
        mid = (lo + hi) // 2
        trial = body_text[:mid] + marker + suffix
        if len(json.dumps({**payload, "body": trial})) <= guard.MAX_OUTBOUND_CHARS:
            best = trial
            lo = mid + 1
        else:
            hi = mid - 1
    return {**payload, "body": best}


# ------------------------------------------------------------------------------------------------ inbound
def annotate(rel: str, branch: str | None, event: dict) -> dict:
    """Add GitHub context to a sentinel event on a mirrored repo. Other repos pass through unchanged."""
    info = _load().get(rel)
    if not info:
        return event
    meta = {"slug": info["slug"], "default_branch": info["default"]}
    if branch is None:
        return {**event, "github": meta}
    pr = info.get("prs", {}).get(branch)
    if not pr:
        return {**event, "github": meta}
    return _annotate_pr(event, meta, pr)


def _annotate_pr(event: dict, meta: dict, pr: dict) -> dict:
    meta.update(pr=pr["number"], head_ref=pr["head_ref"], same_repo=pr["same_repo"], url=pr["url"])
    if pr.get("base_ref"):
        meta["base_ref"] = pr["base_ref"]
    title = review.redact_credentials(pr["title"])
    head = review.redact_credentials(f"Pull request #{pr['number']} by @{pr['author']}: {title}\n{pr['url']}\n\n"
                                     f"Description:\n{(pr.get('body') or '(none)')[:4000]}\n\n")
    return {**event, "github": meta, "title": f"Review PR #{pr['number']}: {title[:62]}",
            "source": f"github:pr/{pr['number']}", "body": head + event["body"]}


def preview_event(slug: str, number: int, repo: Path, gh: GitHub | None = None,
                  remote: str | None = None, *, run_epoch: int | None = None, include_drafts: bool = False) -> dict:
    """Fetch one open PR into a caller-owned temporary repository."""
    from .sentinel import branch_event

    guard.validate_slug(slug)
    if type(number) is not int or number < 1:
        raise ValueError("Pull request number must be positive.")
    run_epoch = epoch() if run_epoch is None else run_epoch
    assert_live(run_epoch, "PR preview")
    gh = gh or GitHub()
    pr = gh.get(f"repos/{slug}/pulls/{number}", run_epoch=run_epoch)
    if not isinstance(pr, dict) or pr.get("number") != number:
        raise GitHubError("GitHub returned unexpected pull request metadata.")
    if pr.get("state") != "open" or (pr.get("draft") and not include_drafts):
        raise GitHubError("Choose an open pull request that is ready for review.")
    head, base = pr.get("head"), pr.get("base")
    if (not isinstance(head, dict) or not isinstance(base, dict)
            or any(not isinstance(ref.get("ref"), str) or not ref["ref"] for ref in (head, base))
            or not COMMIT_SHA.fullmatch(str(head.get("sha", "")))):
        raise GitHubError("GitHub did not provide the head commit and target branch.")
    target_ref = f"refs/heads/{base['ref']}"
    _git(None, "check-ref-format", target_ref, run_epoch=run_epoch)
    _git(None, "init", "-q", str(repo), run_epoch=run_epoch)
    _git(repo, "remote", "add", "origin", remote or f"https://github.com/{slug}.git", run_epoch=run_epoch)
    branch = f"pr/{number}"
    _git(repo, *CRED, "fetch", "-q", "--no-tags", "origin",
         f"{target_ref}:refs/remotes/origin/target", f"refs/pull/{number}/head:refs/heads/{branch}",
         run_epoch=run_epoch)
    if _git(repo, "rev-parse", "--verify", branch, run_epoch=run_epoch) != head["sha"]:
        raise StaleReview("Pull request changed while fetching. Run the preview again.")
    # The pull request's base.sha can lag behind the current target branch.
    base_tip = _git(repo, "rev-parse", "--verify", "refs/remotes/origin/target", run_epoch=run_epoch)
    merge_base = _git(repo, "merge-base", base_tip, head["sha"], run_epoch=run_epoch)
    if merge_base == head["sha"]:
        raise GitHubError("The pull request has no changes against its merge base.")
    event = branch_event(str(repo), branch, base["ref"], head["sha"], merge_base)
    meta = {"slug": slug, "default_branch": base["ref"], "base_tip": base_tip}
    info = {
        "number": number, "title": pr.get("title") or "", "body": pr.get("body") or "",
        "url": f"https://github.com/{slug}/pull/{number}", "author": (pr.get("user") or {}).get("login", "?"),
        "head_ref": head["ref"], "base_ref": base["ref"],
        "same_repo": ((head.get("repo") or {}).get("full_name") or "").casefold() == slug.casefold(),
    }
    assert_live(run_epoch, "PR preview")
    return {**_annotate_pr(event, meta, info), "preview": True}


class GitHubWatcher:
    def __init__(self, slugs: list[str], gh: GitHub | None = None, remote=None, every_s: float = SYNC_EVERY_S,
                 pr_only: bool = False, deliver=None):
        for s in slugs:
            guard.validate_slug(s)
        self.slugs, self.gh, self.every_s = slugs, gh or GitHub(), every_s
        self.remote = remote or (lambda slug: f"https://github.com/{slug}.git")
        self.pr_only = pr_only
        self.deliver = deliver
        self.last = 0.0
        self.trace = Trace("_github")

    @property
    def repos(self) -> list[str]:
        return [mirror_rel(s) for s in self.slugs]

    def poll(self, force: bool = False) -> list[dict]:
        if not force and time.time() - self.last < self.every_s:
            return []
        self.last = time.time()
        events = []
        for slug in self.slugs:
            if killed():
                break
            try:
                events += self.sync(slug)
            except Cancelled:
                break
            except (GitHubError, subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError) as e:
                self.trace.log("github_error", slug=slug, error=f"{type(e).__name__}: {e}"[:400])
        return events

    def sync(self, slug: str) -> list[dict]:
        if killed():
            return []
        rel = mirror_rel(slug)
        repo = ROOT / rel
        default = self.gh.get(f"repos/{slug}")["default_branch"]
        if not (repo / ".git").exists():
            repo.parent.mkdir(parents=True, exist_ok=True)
            _git(None, *CRED, "clone", "-q", self.remote(slug), str(repo))
        _git(repo, *CRED, "fetch", "-q", "--prune", "origin")
        _git(repo, "checkout", "-q", "-f", "-B", default, f"origin/{default}")
        default_sha = _git(repo, "rev-parse", default)

        prs = {}
        refspecs = []
        base_refs = set()
        for pr in self.gh.pages(f"repos/{slug}/pulls?state=open&per_page=50", 50):
            if pr.get("draft"):
                continue
            head_repo = (pr.get("head") or {}).get("repo") or {}
            same_repo = head_repo.get("full_name", "").casefold() == slug.casefold()
            if same_repo and pr["head"]["ref"].startswith("prowl/"):
                continue
            n, branch = pr["number"], f"pr/{pr['number']}"
            base_ref = (pr.get("base") or {}).get("ref") or default
            refspecs.append(f"+refs/pull/{n}/head:refs/heads/{branch}")
            if base_ref != default:
                base_refs.add(base_ref)
            prs[branch] = {"number": n, "title": pr.get("title") or "", "body": pr.get("body") or "",
                           "url": pr.get("html_url", ""), "author": (pr.get("user") or {}).get("login", "?"),
                           "head_ref": pr["head"]["ref"], "head_sha": pr["head"]["sha"], "base_ref": base_ref,
                           "same_repo": same_repo}
        for i in range(0, len(refspecs), 50):
            if killed():
                return []
            _git(repo, *CRED, "fetch", "-q", "origin", *refspecs[i:i + 50])
        missing_bases = [
            f"+refs/heads/{b}:refs/remotes/origin/{b}"
            for b in sorted(base_refs)
            if subprocess.run([*GIT, "-C", str(repo), "rev-parse", "--verify", "-q", f"refs/remotes/origin/{b}"],
                              capture_output=True).returncode != 0
        ]
        if missing_bases and not killed():
            try:
                _git(repo, *CRED, "fetch", "-q", "origin", *missing_bases)
            except subprocess.CalledProcessError:
                pass
        for b in _git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/pr/").splitlines():
            if b and b not in prs:  # no longer eligible (closed, draft, or generated by prOwl)
                _git(repo, "branch", "-q", "-D", "--", b)
        if killed():
            return []

        repo_state = _load().get(rel, {})
        if self.pr_only:
            _update_state(rel, lambda cur: {**cur, "slug": slug, "default": default, "prs": prs})
            self.trace.log("github_synced", slug=slug, default=default, open_prs=sorted(prs), new_issues=0)
            return []
        initial = "issues_seen" not in repo_state
        actions_seen = set(repo_state.get("actions_seen", []))
        events = []

        from . import memory
        from .sentinel import branch_open, signature

        try:
            runs = self.gh.failed_runs(slug, default)
        except GitHubError as e:
            self.trace.log("github_error", slug=slug, error=f"actions: {type(e).__name__}: {e}"[:400])
            runs = []
        for r in runs:
            if killed():
                break
            rid = r.get("id")
            if rid is None or rid in actions_seen:
                continue
            if r.get("conclusion") != "failure" or r.get("head_sha") != default_sha:
                continue
            try:
                raw_log = self.gh.failed_run_log(slug, rid)
            except GitHubError as e:
                self.trace.log("github_error", slug=slug, run_id=rid, error=f"actions_log: {type(e).__name__}: {e}"[:400])
                continue
            actions_seen.add(rid)
            tail_log = LOG_PREFIX_RE.sub("", ANSI_RE.sub("", raw_log or ""))[-8000:]
            sig = signature(tail_log)
            prev = memory.find(rel, sig)
            if prev and prev.get("outcome") == "fix_proposed" and branch_open(repo, prev.get("branch"), default):
                continue
            self.trace.log("actions_detected", slug=slug, run_id=rid, signature=sig)
            events.append({
                "type": "ci_failure", "repo": rel, "ref": default_sha, "signature": sig,
                "source": f"github:actions/{rid}",
                "title": f"CI failed: {(r.get('name') or 'Actions')[:60]} at {default_sha[:7]}",
                "body": f"Workflow {r.get('name') or 'CI'} run #{rid} failed on {default} ({default_sha[:7]})\n"
                        f"{r.get('html_url', '')}\n\n{tail_log}",
                "github": {"slug": slug, "default_branch": default, "actions_run": rid},
            })

        seen = set(repo_state.get("issues_seen", []))
        raw_issues = list(self.gh.pages(f"repos/{slug}/issues?state=open&per_page=100&sort=created&direction=desc", 100))
        non_pr = [it for it in raw_issues if "pull_request" not in it]
        emit_limit = 1 if (initial and len(non_pr) > 10) else MAX_NEW_ISSUES
        emitted_issues = 0
        for it in non_pr:
            if killed():
                break
            n = it["number"]
            if n in seen:
                continue
            if MARK in (it.get("body") or ""):  # opened by prOwl itself
                seen.add(n)
                continue
            if emitted_issues >= emit_limit:
                if not initial:
                    break  # the rest wait for the next sync
                seen.add(n)
                continue
            seen.add(n)
            emitted_issues += 1
            events.append({"type": "issue", "repo": rel, "title": f"Issue #{n}: {(it.get('title') or '')[:80]}",
                           "source": f"github:issue/{n}",
                           "body": f"Issue #{n} by @{(it.get('user') or {}).get('login', '?')}: {it.get('title') or ''}\n"
                                   f"{it.get('html_url', '')}\n\n{it.get('body') or '(no description)'}",
                           "github": {"slug": slug, "default_branch": default, "issue": n}})
        if self.deliver:
            for event in events:
                self.deliver(event)
        _update_state(rel, lambda cur: {
            "slug": slug, "default": default, "prs": prs,
            "issues_seen": sorted(seen | set(cur.get("issues_seen", []))),
            "actions_seen": sorted(actions_seen | set(cur.get("actions_seen", []))),
        })
        self.trace.log("github_synced", slug=slug, default=default, open_prs=sorted(prs),
                       new_issues=emitted_issues)
        return events


# ------------------------------------------------------------------------------------------------ outbound
def _read(box: Path, name: str) -> str:
    p = box / name
    if p.is_symlink():
        raise GitHubError("GitHub publication artifacts must be regular files")
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def _fix_actions(event: dict, res: dict, box: Path, footer: str, closes: str = "") -> list[dict]:
    meta, slug, branch = event["github"], event["github"]["slug"], res["branch"]
    body = _read(box, "pull_request.md")
    title = (body.splitlines()[0].lstrip("# ").strip() if body else "") or event.get("title", "prOwl fix")
    payload = _fit_payload_body(
        {"title": title[:200], "head": branch, "base": meta["default_branch"], "draft": True},
        body, closes + footer,
    )
    return [{"do": "push", "branch": branch, "what": f"push verified fix branch {branch}"},
            {"do": "api", "path": f"repos/{slug}/pulls", "what": f"open a draft PR from {branch}", "payload": payload}]


def plan(event: dict, res: dict) -> list[dict]:
    """What to post for this run's outcome. Nothing is posted for a run that did not end cleanly."""
    meta = event.get("github") or {}
    slug, box, outcome = meta.get("slug"), OUTBOX / res["run_id"], res.get("outcome")
    if event.get("preview") or not slug or not box.exists():
        return []
    footer = f"\n\n{MARK}\n_Posted by prOwl, an AI agent (run `{res['run_id']}`)._"
    acts: list[dict] = []
    if event["type"] == "pull_request" and meta.get("pr") and outcome == "report:review":
        n = meta["pr"]
        rv = json.loads(_read(box, "review.json") or "{}")
        verdict = rv.get("verdict")
        anchored = [f for f in rv.get("findings", []) if f.get("anchored")]
        general = [f for f in rv.get("findings", []) if not f.get("anchored")]
        evidence = rv.get("evidence") or {}
        policy = ""
        if verdict == "request_changes":
            anchored_blocker = any(f.get("severity") in {"high", "medium"} and f.get("anchored") for f in anchored)
            new_failures = evidence.get("new_failures")
            if not event.get("base") or not (anchored_blocker or type(new_failures) is int and new_failures > 0):
                verdict = "comment"
                policy = ("Published as a comment. A change request requires a medium or high finding anchored to a "
                          "verified diff line, or a test failure seen on the PR head and absent on its merge base.")
        elif verdict == "approve":
            verdict = "comment"
            policy = "Published as a comment. Approval is a human decision."
        body = (f"**Verdict: {verdict.replace('_', ' ')}**\n\n" if verdict else "") + rv.get("body", "")
        if policy:
            body = f"**Publication policy**\n{policy}\n\n{body}"
        if evidence:
            body = f"**Review evidence**\n{review.format_evidence(evidence)}\n\n{body}"
        if general:
            body += "\n\n**Other findings**\n" + "".join(f"\n- **{f['severity']}** `{f['path']}:{f['line']}`: {f['body']}"
                                                     for f in general)
        fixup = res.get("branch")
        if fixup and res.get("verified"):
            acts.append({"do": "push", "branch": fixup, "what": f"push fixup branch {fixup}"})
            if meta.get("same_repo"):
                fx = _read(box, "fixup.md")
                fx_payload = _fit_payload_body(
                    {"title": f"Fixups for #{n}: " + (fx.splitlines()[0].lstrip("# ").strip() if fx else "tidy-ups"),
                     "head": fixup, "base": meta["head_ref"], "draft": True},
                    fx, footer,
                )
                acts.append({"do": "api", "path": f"repos/{slug}/pulls",
                             "what": f"open a draft PR with the fixup into {meta['head_ref']}", "payload": fx_payload})
            body += (f"\n\nBehaviour-identical tidy-ups (formatting, comments) are on `{fixup}`"
                     + (", with a draft PR into this branch." if meta.get("same_repo") else ".") + " Nothing was pushed to your branch.")
        elif fixup:
            body += "\n\nA formatting fixup was prepared but failed re-testing in a clean checkout, so it was not pushed."
        comments = [{"path": f["path"], "line": f["line"], "side": f.get("side", "RIGHT"),
                     "body": f"**{f['severity']}**: {f['body']}" + (f"\n\n```suggestion\n{f['suggestion']}\n```" if f.get("suggestion") else "")}
                    for f in anchored]
        rev_payload = _fit_payload_body(
            {"commit_id": event["ref"], "event": "REQUEST_CHANGES" if verdict == "request_changes" else "COMMENT",
             "comments": comments},
            body, footer,
        )
        acts.append({"do": "api", "path": f"repos/{slug}/pulls/{n}/reviews",
                     "what": f"review PR #{n}: {verdict or 'comment'}, {len(comments)} line comment(s)",
                     "payload": rev_payload})
    elif event["type"] in ("ci_failure", "issue"):
        issue = meta.get("issue")
        if outcome == "fix_proposed" and res.get("branch") and res.get("verified"):
            acts += _fix_actions(event, res, box, footer, f"\n\nFixes #{issue}" if issue else "")
            # a CI fix speaks for itself as a PR; an issue also gets a reply pointing to it
            note = (f"A fix that passes the tests (re-checked in a clean checkout) is on `{res['branch']}`, "
                    "with a draft pull request." if issue else "")
        elif outcome == "fix_proposed" and res.get("branch"):
            note = _read(box, "verification_failed.md") or "A fix was proposed but failed independent verification."
        else:
            note = next((t for t in (_read(box, n) for n in ("diagnosis.md", "triage.md", "escalation.md")) if t), "")
        if note and issue:
            acts.append({"do": "api", "path": f"repos/{slug}/issues/{issue}/comments", "what": f"comment on issue #{issue}",
                         "payload": _fit_payload_body({}, note, footer)})
        elif note and event["type"] == "ci_failure":
            acts.append({"do": "api", "path": f"repos/{slug}/issues", "what": "open an issue about the failing build",
                         "payload": _fit_payload_body({"title": f"prOwl: {event.get('title', 'tests fail')}"[:200]}, note, footer)})
    return acts


def _require_current_pr(gh: GitHub, event: dict, *, run_epoch: int | None = None) -> None:
    meta = event["github"]
    number = meta["pr"]
    if type(number) is not int or number < 1:
        raise GitHubError("invalid pull request number")
    guard.validate_slug(meta["slug"])
    pr = _preflight_read(gh, f"repos/{meta['slug']}/pulls/{number}", run_epoch=run_epoch)
    if not isinstance(pr, dict):
        raise ReviewPreflightError("GitHub returned invalid pull request metadata")
    if pr.get("state") != "open" or pr.get("draft"):
        raise StaleReview("pull request is closed or draft")
    head, base = pr.get("head") or {}, pr.get("base") or {}
    if not isinstance(head, dict) or not isinstance(base, dict):
        raise ReviewPreflightError("GitHub returned invalid head or target metadata")
    head_sha = head.get("sha")
    if not isinstance(head_sha, str) or not COMMIT_SHA.fullmatch(head_sha) or not head.get("ref"):
        raise ReviewPreflightError("GitHub did not report a valid head commit and branch")
    base_ref = base.get("ref")
    if (meta.get("base_ref") or event.get("base")) and (not isinstance(base_ref, str) or not base_ref):
        raise ReviewPreflightError("GitHub did not report the target branch")
    if head_sha != event.get("ref") or head.get("ref") != meta["head_ref"]:
        raise StaleReview("pull request head changed since the review")
    if meta.get("base_ref") and base_ref != meta["base_ref"]:
        raise StaleReview("pull request was retargeted since the review")
    reviewed_base = event.get("base")
    if not reviewed_base:  # Older manual events may only pin the head.
        return
    ref = _preflight_read(gh, f"repos/{meta['slug']}/git/ref/heads/{quote(base_ref, safe='/')}", run_epoch=run_epoch)
    target = ref.get("object") if isinstance(ref, dict) else None
    base_tip = target.get("sha") if isinstance(target, dict) else None
    if not isinstance(base_tip, str) or not COMMIT_SHA.fullmatch(base_tip):
        raise ReviewPreflightError("GitHub did not report a valid target commit")
    if base_tip == meta.get("base_tip"):
        return
    comparison = _preflight_read(gh, f"repos/{meta['slug']}/compare/{base_tip}...{head_sha}?per_page=1", run_epoch=run_epoch)
    merge_base = comparison.get("merge_base_commit") if isinstance(comparison, dict) else None
    actual_base = merge_base.get("sha") if isinstance(merge_base, dict) else None
    if not isinstance(actual_base, str) or not COMMIT_SHA.fullmatch(actual_base):
        raise ReviewPreflightError("GitHub did not report a valid merge base")
    if actual_base != reviewed_base:
        raise StaleReview("pull request merge base changed since the review")


def _preflight_read(gh: GitHub, path: str, *, run_epoch: int | None = None):
    try:
        return gh.get(path, run_epoch=run_epoch)
    except GitHubError as e:
        status = f" (HTTP {e.http_status})" if e.http_status else ""
        raise ReviewPreflightError(f"GitHub snapshot check unavailable{status}") from e


def _require_verified_draft_snapshot(repo: Path, event: dict, branch: str, commit: str, pushing: bool,
                                     run_epoch: int) -> None:
    base_ref = f"refs/heads/{event['github']['default_branch']}"
    branch_ref = f"refs/heads/{branch}"
    try:
        _git(None, "check-ref-format", base_ref, run_epoch=run_epoch)
        local = _git(repo, "rev-parse", "--verify", branch_ref, run_epoch=run_epoch)
        refs = _git(repo, *CRED, "ls-remote", "--symref", "origin", "HEAD", base_ref, branch_ref,
                    run_epoch=run_epoch)
    except (OSError, subprocess.SubprocessError) as e:
        raise ReviewPreflightError("Could not check the verified draft snapshot") from e
    remote = {name: value for value, _, name in (line.partition("\t") for line in refs.splitlines())}
    # HEAD has two lines with --symref. Check the symbolic target separately from the ref tips.
    if f"ref: {base_ref}\tHEAD" not in refs.splitlines() or remote.get(base_ref) != event.get("ref"):
        raise ReviewPreflightError("The remote default branch changed since verification")
    if local != commit or remote.get(branch_ref) != (None if pushing else commit):
        raise ReviewPreflightError("The fix branch changed since verification")


def _post_review_with_fallbacks(gh: GitHub, event: dict, act: dict, err: GitHubError, run_epoch: int | None):
    if not act["path"].endswith("/reviews") or err.http_status != 422:
        raise err
    err_l = str(err).lower()
    slug = event["github"]["slug"]
    new_payload = dict(act["payload"])
    notes = []
    if new_payload.get("comments") and any(k in err_l for k in ("line", "thread", "position")):
        extra = "\n\n**Line findings (detached from diff)**\n" + "".join(
            f"\n- `{c['path']}:{c['line']}`{' (removed line)' if c.get('side') == 'LEFT' else ''}: {c['body']}"
            for c in new_payload["comments"]
        )
        new_payload["comments"] = []
        new_payload = _fit_payload_body(new_payload, new_payload.get("body", ""), extra)
        notes.append("moved stale line comments to review body")
    if new_payload.get("event") != "COMMENT" and "own pull request" in err_l:
        new_payload["event"] = "COMMENT"
        notes.append(f"posted as a comment: {str(err)[:120]}")
    if new_payload == act["payload"]:
        raise err
    guard.check_github_call(slug, act["path"], new_payload)
    _require_current_pr(gh, event, run_epoch=run_epoch)
    assert_live(run_epoch, act["what"])
    result = gh.post(act["path"], new_payload, run_epoch=run_epoch)
    act["payload"] = new_payload
    act["note"] = "; ".join(notes)
    return result


def publish(event: dict, res: dict, gh: GitHub | None = None, live: bool | None = None,
            run_epoch: int | None = None, *, approved: list[dict] | None = None,
            recovery_commit: str | None = None) -> list[dict]:
    """Carry out plan(): live when publishing is enabled, otherwise a dry run that only records the plan."""
    run_epoch = epoch() if run_epoch is None else run_epoch
    box = OUTBOX / res["run_id"]
    with _file_lock(RUNS / res["run_id"] / "publish.lock", local_lock=_PUBLISH_LOCK):
        return _publish(event, res, gh, live, run_epoch, box, approved, recovery_commit)


def _restore_publication(box: Path, acts: list[dict]) -> None:
    """Retain remote receipts and fail closed if the result of a write is unknown."""
    raw = _read(box, "github.json")
    if not raw:
        return
    previous = json.loads(raw)
    if not isinstance(previous, list) or not all(isinstance(a, dict) for a in previous):
        raise GitHubError("invalid GitHub publication journal")
    settled = [a for a in previous if a.get("status") == "done" or a.get("delivery") in {"sending", "unknown"}]
    keys = ("do", "path", "branch", "what")
    for saved in settled:
        act = next((a for a in acts if all(a.get(k) == saved.get(k) for k in keys)), None)
        if act is None:
            raise GitHubError("publication plan changed after a GitHub write was attempted")
        act.update(saved)
        if saved.get("delivery") == "sending":
            act.update(status="failed: delivery uncertain after restart; check GitHub before trying again", delivery="unknown")


def _reconcile_pushes(repo: Path, acts: list[dict], trace: Trace, run_epoch: int) -> None:
    """Ask the remote whether an uncertain push put the branch at our commit. Confirmed means done; absent means not sent,
    so it can be treated as unsent. If the remote cannot be asked, it stays uncertain."""
    for a in acts:
        if a.get("do") != "push" or a.get("delivery") != "unknown":
            continue
        try:
            local = _git(repo, "rev-parse", a["branch"])
            remote = _git(repo, *CRED, "ls-remote", "origin", f"refs/heads/{a['branch']}", run_epoch=run_epoch)
        except (subprocess.SubprocessError, OSError, Cancelled):
            continue
        a.pop("delivery", None)
        if remote.split() and remote.split()[0] == local:
            a.update(status="done", note="Confirmed on the remote after a restart.")
        elif not remote:
            a.update(status="dry-run", note="Branch was absent on the remote after restart.")
        else:
            a.update(status="failed: the remote branch points elsewhere; check GitHub", delivery="unknown")
        trace.log("publication_reconciled", what=a["what"], status=a["status"])


def _draft_pr_number(pr: object, slug: str, payload: dict, sha: str) -> int | None:
    if not isinstance(pr, dict) or type(pr.get("number")) is not int or pr["number"] <= 0:
        return None
    head, base, body = pr.get("head"), pr.get("base"), pr.get("body")
    if not isinstance(head, dict) or not isinstance(base, dict) or not isinstance(body, str):
        return None
    source_repo = head.get("repo")
    if not isinstance(source_repo, dict) or str(source_repo.get("full_name", "")).casefold() != slug.casefold():
        return None
    if (head.get("ref") != payload["head"] or head.get("sha") != sha or base.get("ref") != payload["base"]
            or body.replace("\r\n", "\n") != payload["body"].replace("\r\n", "\n")):
        return None
    return pr["number"]


def _reconcile_draft_pr(repo: Path, gh: GitHub, slug: str, act: dict, trace: Trace, run_epoch: int) -> None:
    """Confirm an uncertain draft by its own branch, commit, target and exact posted body."""
    endpoint = f"repos/{slug}/pulls"
    if act.get("path") != endpoint or act.get("delivery") != "unknown":
        return
    payload = act["payload"]
    if not all(isinstance(payload.get(key), str) and payload[key] for key in ("head", "base", "body")):
        return
    owner = slug.split("/", 1)[0]
    query = urlencode({"state": "all", "head": f"{owner}:{payload['head']}", "base": payload["base"], "per_page": 100})
    try:
        guard.check_github_call(slug, endpoint, payload)
        assert_live(run_epoch, "confirm prior draft delivery")
        sha = _git(repo, "rev-parse", "--verify", f"refs/heads/{payload['head']}", run_epoch=run_epoch)
        if not COMMIT_SHA.fullmatch(sha):
            return
        candidates = gh.get(f"{endpoint}?{query}", run_epoch=run_epoch)
        assert_live(run_epoch, "confirm prior draft delivery")
    except (guard.Blocked, GitHubError, subprocess.SubprocessError, OSError, Cancelled):
        return
    if not isinstance(candidates, list) or len(candidates) >= 100:
        return
    matches = [number for pr in candidates if (number := _draft_pr_number(pr, slug, payload, sha)) is not None]
    if len(matches) != 1:
        return
    url = f"https://github.com/{slug}/pull/{matches[0]}"
    act.pop("delivery")
    act.update(status="done", url=url, note="Confirmed the existing draft PR on GitHub.")
    trace.log("publication_reconciled", what=act["what"], status=act["status"], url=url)


def _publish(event: dict, res: dict, gh: GitHub | None, live: bool | None, run_epoch: int, box: Path,
             approved: list[dict] | None, recovery_commit: str | None) -> list[dict]:
    acts = plan(event, res)
    if approved is not None:
        keys = ("do", "path", "branch", "what", "payload")
        intents = [tuple(a.get(k) for k in keys) for a in acts]
        staged = [tuple(a.get(k) for k in keys) for a in approved]
        # Completed fallback reviews may have a different wire payload. Only compare pending intent.
        if len(intents) != len(staged) or any(
            current != expected for current, expected, action in zip(intents, staged, approved)
            if action.get("status") != "done"
        ):
            raise ApprovalChanged("Staged actions changed. Regenerate the review before approving.")
    if not acts:
        return []
    _restore_publication(box, acts)
    live = (publishing() and not requires_approval()) if live is None else live
    if recovery_commit is not None and (
        not live or approved is not None or event["type"] != "ci_failure" or res.get("outcome") != "fix_proposed"
        or res.get("verified") is not True or recovery_commit != res.get("recovery_commit")
        or not COMMIT_SHA.fullmatch(recovery_commit)
    ):
        raise GitHubError("Publication recovery requires a verified CI draft snapshot")
    gh = gh or GitHub()
    repo, slug = ROOT / event["repo"], event["github"]["slug"]
    trace = Trace(res["run_id"])
    trace.step, trace.cost = res.get("steps", 0), res.get("cost_usd", 0)
    _reconcile_pushes(repo, acts, trace, run_epoch)
    for index, a in enumerate(acts):
        _reconcile_draft_pr(repo, gh, slug, a, trace, run_epoch)
        if a.get("status") == "done":
            continue
        if a.get("delivery") == "unknown":
            break
        try:
            assert_live(run_epoch, a["what"])
            if live and event["type"] == "pull_request":
                _require_current_pr(gh, event, run_epoch=run_epoch)
                assert_live(run_epoch, a["what"])
            if a["do"] == "push":
                guard.check_branch(a["branch"])
            else:
                guard.check_github_call(slug, a["path"], a["payload"])
            if live:
                if recovery_commit is not None:
                    _require_verified_draft_snapshot(repo, event, res["branch"], recovery_commit,
                                                     a["do"] == "push", run_epoch)
                    a.pop("note", None)
                # Record intent before the irreversible call. A crash can leave delivery unknown, never re-send blindly.
                a.update(status="sending", delivery="sending")
                _write_report(box, acts, live)
                trace.log("github_dispatch", what=a["what"], live=True)
                try:
                    assert_live(run_epoch, a["what"])
                except Cancelled:
                    a.pop("delivery", None)  # stopped before the call: known not sent, so a retry is safe
                    raise
                if a["do"] == "push":
                    branch_ref = f"refs/heads/{a['branch']}"
                    # The empty lease permits branch creation only, even if a ref appears after the snapshot check.
                    lease = [f"--force-with-lease={branch_ref}:"] if recovery_commit is not None else []
                    _git(repo, *CRED, "push", "-q", *lease, "origin", f"{recovery_commit or branch_ref}:{branch_ref}",
                         run_epoch=run_epoch)
                else:
                    try:
                        out = gh.post(a["path"], a["payload"], run_epoch=run_epoch)
                    except GitHubError as e:
                        out = _post_review_with_fallbacks(gh, event, a, e, run_epoch)
                    a["url"] = (out or {}).get("html_url")
                    if a["path"].endswith("/reviews") and (state := (out or {}).get("state")) in {
                        "COMMENTED", "CHANGES_REQUESTED",
                    }:
                        a["review_state"] = state
                a.pop("delivery")
            a["status"] = "done" if live else "dry-run"
            if live:
                for pending in acts[index + 1:]:
                    pending.setdefault("status", "dry-run")  # a restart can continue after the last acknowledgement
        except Cancelled as e:
            a["status"] = f"cancelled: {e}"
            if a.get("delivery") == "sending":
                a.update(delivery="unknown", note="Delivery uncertain. Check GitHub before trying again.")
            _write_report(box, acts, live)
            trace.log("cancelled", tool="github_publish", what=a["what"], reason=str(e), code=e.code)
            break
        except StaleReview as e:
            a["status"] = f"skipped: {e}"
            a.pop("delivery", None)  # A stale fallback can only follow an explicit rejection.
        except ReviewPreflightError as e:
            a.pop("delivery", None)
            a.update(status="dry-run", note=f"{e}. Approve to retry the check.")
        except (guard.Blocked, GitHubError, subprocess.SubprocessError, OSError) as e:
            a["status"] = f"failed: {type(e).__name__}: {str(e)[:300]}"
            if a.get("delivery") == "sending":
                status = getattr(e, "http_status", None)
                if status is not None and 400 <= status < 500 and status != 408:
                    a.pop("delivery")
                    a.update(status="dry-run", note=f"GitHub rejected the write (HTTP {status}). Approve to retry.")
                else:
                    a.update(delivery="unknown", note="Delivery uncertain. Check GitHub before trying again.")
        if live:
            _write_report(box, acts, live)
        trace.log("github_publish", what=a["what"], status=a["status"], url=a.get("url"), note=a.get("note"), live=live)
        if a["status"].startswith(("failed", "skipped")) or (live and a["status"] == "dry-run"):
            break  # later steps (a PR from a branch that was not pushed) depend on earlier ones
    _write_report(box, acts, live)
    return acts


def _write_report(box: Path, acts: list[dict], live: bool) -> None:
    has_delivery = live or any(a.get("status") == "done" or a.get("delivery") for a in acts)
    head = ("GitHub publication status:" if has_delivery else
            "Dry run: nothing was posted. With `watch --publish` (PROWL_GITHUB_PUBLISH=1) prOwl would:")
    lines = [f"# GitHub\n\n{head}\n"]
    for a in acts:
        mark = {"done": "posted", "dry-run": "planned"}.get(a.get("status", ""), a.get("status", "not attempted"))
        lines.append(f"- **{mark}**: {a['what']}" + (f" ({a['url']})" if a.get("url") else "") + (f". {a['note']}" if a.get("note") else ""))
    _atomic_write(box / "github.md", "\n".join(lines) + "\n")
    _atomic_write(box / "github.json", json.dumps(acts, indent=1, default=str))

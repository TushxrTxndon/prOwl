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
import time
from pathlib import Path

from . import guard
from .tools import GIT, OUTBOX
from .trace import ROOT, RUNS, Cancelled, Trace, _atomic_write, assert_live, killed

STATE = RUNS / "github.json"
MARK = "<!-- prowl -->"  # on everything prOwl posts, so it never triages its own issues
SLUG = guard.SLUG_RE
SYNC_EVERY_S = 30
MAX_NEW_ISSUES = 5
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CRED = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]  # git auth via gh, no token here


class GitHubError(Exception):
    pass


def gh_cli(args: list[str], payload: dict | None = None) -> str:
    try:
        r = subprocess.run(["gh", *args], input=json.dumps(payload) if payload is not None else None,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise GitHubError(f"gh CLI not usable: {e}")
    if r.returncode != 0:
        raise GitHubError(f"gh {' '.join(args[:3])}: {(r.stderr or r.stdout).strip()[:400]}")
    return r.stdout


class GitHub:
    """A thin wrapper over the gh CLI. Tests swap `runner` for a fake."""

    def __init__(self, runner=gh_cli):
        self.runner = runner

    def get(self, path: str):
        return json.loads(self.runner(["api", path]) or "null")

    def post(self, path: str, payload: dict):
        return json.loads(self.runner(["api", "-X", "POST", path, "--input", "-"], payload) or "null")

    def failed_runs(self, slug: str, branch: str) -> list[dict]:
        data = self.get(f"repos/{slug}/actions/runs?branch={branch}&per_page=5")
        return list((data or {}).get("workflow_runs") or [])

    def failed_run_log(self, slug: str, run_id: int) -> str:
        return self.runner(["run", "view", str(run_id), "--repo", slug, "--log-failed"])


def _git(repo: Path | None, *args: str) -> str:
    cmd = [*GIT, *(["-C", str(repo)] if repo else []), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True, encoding="utf-8", errors="replace",
                          timeout=300).stdout.strip()


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    _atomic_write(STATE, json.dumps(data, indent=1))


def mirror_rel(slug: str) -> str:
    return f"sandbox/gh/{slug.replace('/', '__')}"


def publishing() -> bool:
    return os.getenv("PROWL_GITHUB_PUBLISH", "").strip() == "1"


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
    meta.update(pr=pr["number"], head_ref=pr["head_ref"], same_repo=pr["same_repo"], url=pr["url"])
    if pr.get("base_ref"):
        meta["base_ref"] = pr["base_ref"]
    head = (f"Pull request #{pr['number']} by @{pr['author']}: {pr['title']}\n{pr['url']}\n\n"
            f"Description:\n{(pr.get('body') or '(none)')[:4000]}\n\n")
    return {**event, "github": meta, "title": f"Review PR #{pr['number']}: {pr['title'][:62]}",
            "source": f"github:pr/{pr['number']}", "body": head + event["body"]}


class GitHubWatcher:
    def __init__(self, slugs: list[str], gh: GitHub | None = None, remote=None, every_s: float = SYNC_EVERY_S):
        for s in slugs:
            guard.validate_slug(s)
        self.slugs, self.gh, self.every_s = slugs, gh or GitHub(), every_s
        self.remote = remote or (lambda slug: f"https://github.com/{slug}.git")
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
        for pr in self.gh.get(f"repos/{slug}/pulls?state=open&per_page=50"):
            n, branch = pr["number"], f"pr/{pr['number']}"
            base_ref = (pr.get("base") or {}).get("ref") or default
            refspecs.append(f"+refs/pull/{n}/head:refs/heads/{branch}")
            if base_ref != default:
                base_refs.add(base_ref)
            head_repo = (pr.get("head") or {}).get("repo") or {}
            prs[branch] = {"number": n, "title": pr.get("title") or "", "body": pr.get("body") or "",
                           "url": pr.get("html_url", ""), "author": (pr.get("user") or {}).get("login", "?"),
                           "head_ref": pr["head"]["ref"], "head_sha": pr["head"]["sha"], "base_ref": base_ref,
                           "same_repo": head_repo.get("full_name") == slug}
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
            if b and b not in prs:  # closed or merged: nothing left to review
                _git(repo, "branch", "-q", "-D", b)
        if killed():
            return []

        state = _load()
        repo_state = state.get(rel, {})
        initial = rel not in state
        actions_seen = set(repo_state.get("actions_seen", []))
        events = []

        from . import memory
        from .sentinel import branch_open, signature

        try:
            runs = self.gh.failed_runs(slug, default)
        except GitHubError:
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
            except GitHubError:
                continue
            actions_seen.add(rid)
            tail_log = ANSI_RE.sub("", raw_log or "")[-8000:]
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
        raw_issues = self.gh.get(f"repos/{slug}/issues?state=open&per_page=100&sort=created&direction=desc") or []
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
        state[rel] = {
            "slug": slug, "default": default, "prs": prs,
            "issues_seen": sorted(seen), "actions_seen": sorted(actions_seen),
        }
        _save(state)
        self.trace.log("github_synced", slug=slug, default=default, open_prs=sorted(prs),
                       new_issues=emitted_issues)
        return events


# ------------------------------------------------------------------------------------------------ outbound
def _read(box: Path, name: str) -> str:
    p = box / name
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
    if not slug or not box.exists():
        return []
    footer = f"\n\n{MARK}\n_Posted by prOwl, an AI agent (run `{res['run_id']}`)._"
    acts: list[dict] = []
    if event["type"] == "pull_request" and meta.get("pr") and outcome == "report:review":
        n = meta["pr"]
        rv = json.loads(_read(box, "review.json") or "{}")
        verdict = rv.get("verdict")
        anchored = [f for f in rv.get("findings", []) if f.get("anchored")]
        general = [f for f in rv.get("findings", []) if not f.get("anchored")]
        body = (f"**Verdict: {verdict.replace('_', ' ')}**\n\n" if verdict else "") + rv.get("body", "")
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
        comments = [{"path": f["path"], "line": f["line"], "side": "RIGHT",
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


def _post_review_with_fallbacks(gh: GitHub, slug: str, act: dict, err: GitHubError):
    if not act["path"].endswith("/reviews"):
        raise err
    err_l = str(err).lower()
    new_payload = dict(act["payload"])
    notes = []
    if new_payload.get("comments") and any(k in err_l for k in ("422", "line", "thread", "could not be resolved", "position")):
        extra = "\n\n**Line findings (detached from diff)**\n" + "".join(
            f"\n- `{c['path']}:{c['line']}`: {c['body']}" for c in new_payload["comments"]
        )
        new_payload["comments"] = []
        new_payload = _fit_payload_body(new_payload, new_payload.get("body", ""), extra)
        notes.append("moved stale line comments to review body")
    if new_payload.get("event") != "COMMENT" and ("own pull request" in err_l or "request_changes" in err_l or not notes):
        new_payload["event"] = "COMMENT"
        notes.append(f"posted as a comment: {str(err)[:120]}")
    if new_payload == act["payload"]:
        raise err
    guard.check_github_call(slug, act["path"], new_payload)
    act["payload"] = new_payload
    act["note"] = "; ".join(notes)
    try:
        return gh.post(act["path"], act["payload"])
    except GitHubError as e2:
        if act["payload"].get("event") == "COMMENT":
            raise
        fallback = {**act["payload"], "event": "COMMENT"}
        guard.check_github_call(slug, act["path"], fallback)
        act["payload"] = fallback
        act["note"] = f"{act['note']}; posted as a comment: {str(e2)[:120]}"
        return gh.post(act["path"], act["payload"])


def publish(event: dict, res: dict, gh: GitHub | None = None, live: bool | None = None, run_epoch: int | None = None) -> list[dict]:
    """Carry out plan(): live when publishing is enabled, otherwise a dry run that only records the plan."""
    acts = plan(event, res)
    if not acts:
        return []
    hitl = os.getenv("PROWL_GITHUB_HITL", "").strip() == "1"
    live = (publishing() and not hitl) if live is None else live
    gh = gh or GitHub()
    repo, slug = ROOT / event["repo"], event["github"]["slug"]
    trace = Trace(res["run_id"])
    trace.step, trace.cost = res.get("steps", 0), res.get("cost_usd", 0)
    for a in acts:
        try:
            assert_live(run_epoch, a["what"])
            if a["do"] == "push":
                guard.check_branch(a["branch"])
                if live:
                    _git(repo, *CRED, "push", "-q", "origin", f"refs/heads/{a['branch']}:refs/heads/{a['branch']}")
            else:
                guard.check_github_call(slug, a["path"], a["payload"])
                if live:
                    try:
                        out = gh.post(a["path"], a["payload"])
                    except GitHubError as e:
                        out = _post_review_with_fallbacks(gh, slug, a, e)
                    a["url"] = (out or {}).get("html_url")
            a["status"] = "done" if live else "dry-run"
        except Cancelled as e:
            a["status"] = f"cancelled: {e}"
            trace.log("cancelled", tool="github_publish", what=a["what"], reason=str(e))
            break
        except (guard.Blocked, GitHubError, subprocess.SubprocessError, OSError) as e:
            a["status"] = f"failed: {type(e).__name__}: {str(e)[:300]}"
        trace.log("github_publish", what=a["what"], status=a["status"], url=a.get("url"), live=live)
        if a["status"].startswith("failed"):
            break  # later steps (a PR from a branch that was not pushed) depend on earlier ones
    _write_report(OUTBOX / res["run_id"], acts, live)
    return acts


def _write_report(box: Path, acts: list[dict], live: bool) -> None:
    head = ("Posted to GitHub:" if live else
            "Dry run: nothing was posted. With `watch --publish` (PROWL_GITHUB_PUBLISH=1) prOwl would:")
    lines = [f"# GitHub\n\n{head}\n"]
    for a in acts:
        mark = {"done": "posted", "dry-run": "planned"}.get(a.get("status", ""), a.get("status", "not attempted"))
        lines.append(f"- **{mark}**: {a['what']}" + (f" ({a['url']})" if a.get("url") else "") + (f". {a['note']}" if a.get("note") else ""))
    _atomic_write(box / "github.md", "\n".join(lines) + "\n")
    _atomic_write(box / "github.json", json.dumps(acts, indent=1, default=str))

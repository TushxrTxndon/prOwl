"""GitHub as a source of work and a place to post results.

Inbound (`watch --github owner/name`): Nightshift keeps its own mirror of the repo under sandbox/gh/. Every
SYNC_EVERY_S it fast-forwards the default branch, fetches each open pull request as a local branch `pr/<n>`
and picks up new issues. The sentinel then treats the mirror like any other watched repo: new commits on the
default branch are tested, PR branches are reviewed (annotate() adds the PR's number, description and head).

Outbound (publish()): after a run, what it produced is posted back. **Dry-run unless NIGHTSHIFT_GITHUB_PUBLISH=1**
(`watch --publish`): the planned calls are written to outbox/<run>/github.md and nothing leaves the machine.
Every call passes guard.check_github_call, an explicit allowlist: review a PR (comment or request changes, never
approve), open a draft PR from a nightshift/* branch, open an issue, comment on an issue. Branch pushes pass
guard.check_branch. Auth stays with the gh CLI (`gh auth login`); Nightshift never sees a token.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import guard
from .tools import GIT, OUTBOX
from .trace import ROOT, RUNS, Trace

STATE = RUNS / "github.json"
MARK = "<!-- nightshift -->"  # on everything Nightshift posts, so it never triages its own issues
SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
SYNC_EVERY_S = 30
MAX_NEW_ISSUES = 5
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
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def mirror_rel(slug: str) -> str:
    return f"sandbox/gh/{slug.replace('/', '__')}"


def publishing() -> bool:
    return os.getenv("NIGHTSHIFT_GITHUB_PUBLISH", "").strip() == "1"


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
    head = (f"Pull request #{pr['number']} by @{pr['author']}: {pr['title']}\n{pr['url']}\n\n"
            f"Description:\n{(pr.get('body') or '(none)')[:4000]}\n\n")
    return {**event, "github": meta, "title": f"Review PR #{pr['number']}: {pr['title'][:62]}",
            "source": f"github:pr/{pr['number']}", "body": head + event["body"]}


class GitHubWatcher:
    def __init__(self, slugs: list[str], gh: GitHub | None = None, remote=None, every_s: float = SYNC_EVERY_S):
        for s in slugs:
            if not SLUG.fullmatch(s):
                raise ValueError(f"not a GitHub repo: {s!r} (expected owner/name)")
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
            try:
                events += self.sync(slug)
            except (GitHubError, subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError) as e:
                self.trace.log("github_error", slug=slug, error=f"{type(e).__name__}: {e}"[:400])
        return events

    def sync(self, slug: str) -> list[dict]:
        rel = mirror_rel(slug)
        repo = ROOT / rel
        default = self.gh.get(f"repos/{slug}")["default_branch"]
        if not (repo / ".git").exists():
            repo.parent.mkdir(parents=True, exist_ok=True)
            _git(None, *CRED, "clone", "-q", self.remote(slug), str(repo))
        _git(repo, *CRED, "fetch", "-q", "--prune", "origin")
        _git(repo, "checkout", "-q", "-f", "-B", default, f"origin/{default}")

        prs = {}
        for pr in self.gh.get(f"repos/{slug}/pulls?state=open&per_page=50"):
            n, branch = pr["number"], f"pr/{pr['number']}"
            _git(repo, *CRED, "fetch", "-q", "origin", f"+refs/pull/{n}/head:refs/heads/{branch}")
            head_repo = (pr.get("head") or {}).get("repo") or {}
            prs[branch] = {"number": n, "title": pr.get("title") or "", "body": pr.get("body") or "",
                           "url": pr.get("html_url", ""), "author": (pr.get("user") or {}).get("login", "?"),
                           "head_ref": pr["head"]["ref"], "head_sha": pr["head"]["sha"],
                           "same_repo": head_repo.get("full_name") == slug}
        for b in _git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/pr/").splitlines():
            if b and b not in prs:  # closed or merged: nothing left to review
                _git(repo, "branch", "-q", "-D", b)

        state = _load()
        seen = set(state.get(rel, {}).get("issues_seen", []))
        events = []
        for it in self.gh.get(f"repos/{slug}/issues?state=open&per_page=30&sort=created&direction=asc"):
            n = it["number"]
            if "pull_request" in it or n in seen:
                continue
            if MARK in (it.get("body") or ""):  # opened by Nightshift itself
                seen.add(n)
                continue
            if len(events) >= MAX_NEW_ISSUES:
                break  # the rest wait for the next sync
            seen.add(n)
            events.append({"type": "issue", "repo": rel, "title": f"Issue #{n}: {(it.get('title') or '')[:80]}",
                           "source": f"github:issue/{n}",
                           "body": f"Issue #{n} by @{(it.get('user') or {}).get('login', '?')}: {it.get('title') or ''}\n"
                                   f"{it.get('html_url', '')}\n\n{it.get('body') or '(no description)'}",
                           "github": {"slug": slug, "default_branch": default, "issue": n}})
        state[rel] = {"slug": slug, "default": default, "prs": prs, "issues_seen": sorted(seen)}
        _save(state)
        self.trace.log("github_synced", slug=slug, default=default, open_prs=sorted(prs), new_issues=len(events))
        return events


# ------------------------------------------------------------------------------------------------ outbound
def _read(box: Path, name: str) -> str:
    p = box / name
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def _fix_actions(event: dict, res: dict, box: Path, footer: str, closes: str = "") -> list[dict]:
    meta, slug, branch = event["github"], event["github"]["slug"], res["branch"]
    body = _read(box, "pull_request.md")
    title = (body.splitlines()[0].lstrip("# ").strip() if body else "") or event.get("title", "Nightshift fix")
    return [{"do": "push", "branch": branch, "what": f"push verified fix branch {branch}"},
            {"do": "api", "path": f"repos/{slug}/pulls", "what": f"open a draft PR from {branch}",
             "payload": {"title": title[:200], "head": branch, "base": meta["default_branch"], "draft": True,
                         "body": body + closes + footer}}]


def plan(event: dict, res: dict) -> list[dict]:
    """What to post for this run's outcome. Nothing is posted for a run that did not end cleanly."""
    meta = event.get("github") or {}
    slug, box, outcome = meta.get("slug"), OUTBOX / res["run_id"], res.get("outcome")
    if not slug or not box.exists():
        return []
    footer = f"\n\n{MARK}\n_Posted by Nightshift, an AI agent (run `{res['run_id']}`)._"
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
                acts.append({"do": "api", "path": f"repos/{slug}/pulls", "what": f"open a draft PR with the fixup into {meta['head_ref']}",
                             "payload": {"title": f"Fixups for #{n}: " + (fx.splitlines()[0].lstrip("# ").strip() if fx else "tidy-ups"),
                                         "head": fixup, "base": meta["head_ref"], "draft": True, "body": fx + footer}})
            body += (f"\n\nBehaviour-identical tidy-ups (formatting, comments) are on `{fixup}`"
                     + (", with a draft PR into this branch." if meta.get("same_repo") else ".") + " Nothing was pushed to your branch.")
        elif fixup:
            body += "\n\nA formatting fixup was prepared but failed re-testing in a clean checkout, so it was not pushed."
        comments = [{"path": f["path"], "line": f["line"], "side": "RIGHT",
                     "body": f"**{f['severity']}**: {f['body']}" + (f"\n\n```suggestion\n{f['suggestion']}\n```" if f.get("suggestion") else "")}
                    for f in anchored]
        acts.append({"do": "api", "path": f"repos/{slug}/pulls/{n}/reviews",
                     "what": f"review PR #{n}: {verdict or 'comment'}, {len(comments)} line comment(s)",
                     "payload": {"commit_id": event["ref"], "event": "REQUEST_CHANGES" if verdict == "request_changes" else "COMMENT",
                                 "body": body + footer, "comments": comments}})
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
                         "payload": {"body": note + footer}})
        elif note and event["type"] == "ci_failure":
            acts.append({"do": "api", "path": f"repos/{slug}/issues", "what": "open an issue about the failing build",
                         "payload": {"title": f"Nightshift: {event.get('title', 'tests fail')}"[:200], "body": note + footer}})
    return acts


def publish(event: dict, res: dict, gh: GitHub | None = None, live: bool | None = None) -> list[dict]:
    """Carry out plan(): live when publishing is enabled, otherwise a dry run that only records the plan."""
    acts = plan(event, res)
    if not acts:
        return []
    live = publishing() if live is None else live
    gh = gh or GitHub()
    repo, slug = ROOT / event["repo"], event["github"]["slug"]
    trace = Trace(res["run_id"])
    trace.step, trace.cost = res.get("steps", 0), res.get("cost_usd", 0)
    for a in acts:
        try:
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
                        # GitHub refuses "request changes" on your own PR; the verdict is still in the body
                        if not a["path"].endswith("/reviews") or a["payload"]["event"] == "COMMENT":
                            raise
                        a["payload"] = {**a["payload"], "event": "COMMENT"}
                        a["note"] = f"posted as a comment: {str(e)[:160]}"
                        out = gh.post(a["path"], a["payload"])
                    a["url"] = (out or {}).get("html_url")
            a["status"] = "done" if live else "dry-run"
        except (guard.Blocked, GitHubError, subprocess.SubprocessError, OSError) as e:
            a["status"] = f"failed: {type(e).__name__}: {str(e)[:300]}"
        trace.log("github_publish", what=a["what"], status=a["status"], url=a.get("url"), live=live)
        if a["status"].startswith("failed"):
            break  # later steps (a PR from a branch that was not pushed) depend on earlier ones
    _write_report(OUTBOX / res["run_id"], acts, live)
    return acts


def _write_report(box: Path, acts: list[dict], live: bool) -> None:
    head = ("Posted to GitHub:" if live else
            "Dry run: nothing was posted. With `watch --publish` (NIGHTSHIFT_GITHUB_PUBLISH=1) Nightshift would:")
    lines = [f"# GitHub\n\n{head}\n"]
    for a in acts:
        mark = {"done": "posted", "dry-run": "planned"}.get(a.get("status", ""), a.get("status", "not attempted"))
        lines.append(f"- **{mark}**: {a['what']}" + (f" ({a['url']})" if a.get("url") else "") + (f". {a['note']}" if a.get("note") else ""))
    box.mkdir(parents=True, exist_ok=True)
    (box / "github.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (box / "github.json").write_text(json.dumps(acts, indent=1, default=str), encoding="utf-8")

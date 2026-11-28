# Problem Statement

**Hackathon:** Agentware 2026 · https://agentwarehack.com/#tracks
**Track:** T5 · **Developer Workflow**
**Project:** Nightshift

## The track (as published)

> An agent for the chores between writing code and shipping it. It takes the first pass on the work that interrupts a team all day.

**Example run:**
> A pull request opens. The agent reads the diff, runs the tests, flags the risky change, leaves line comments and pushes the trivial fixes itself.

**Focus areas:** PR triage · code review · failed-build diagnosis · on-call first response

**Trigger:** a pull request opens

## The problem we are solving

Engineering teams lose hours every day to interruptions that sit between writing code and shipping it:

- A build goes red on `main` and someone has to drop what they are doing to find out why.
- A pull request waits for a first review that mostly catches the same obvious problems.
- An issue arrives overnight and nobody triages it until the morning.

These chores are repetitive and urgent, and they fall to whoever is on call. An AI agent could take the first pass on them, but only if it is **trustworthy without supervision**. It must not "fix" CI by deleting tests, push unverified code, leak secrets, or follow instructions planted in a PR description or a build log.

## Our answer: Nightshift

> An on-call agent that fixes CI only when the tests prove it, and otherwise writes up what it found and stops.

Nightshift watches git repos unattended. For every event (failing tests on `main`, a new PR branch, an incoming issue) it works in a throwaway copy of the code and ends in **exactly one** outcome:

| Outcome | When |
| --- | --- |
| **Verified fix** on a `nightshift/<run>` branch | The test suite passes on the exact patched code, and passes again in a clean checkout |
| **Report** (CI diagnosis, PR review, issue triage) | The agent understood the problem but a fix isn't proven or allowed |
| **Escalation** ("needs a human") | Budget hit, risk too high, or the agent is unsure |

Safety rules are enforced in code, not only in the prompt (see [SAFETY.md](SAFETY.md)). Everything is audited (`runs/<id>/trace.jsonl`), there is a live monitor with a kill switch, and a morning digest.

## How the track's focus areas map to Nightshift

| Track focus area | Nightshift today |
| --- | --- |
| Failed-build diagnosis | Sentinel runs the tests on each new commit; the agent reproduces the failure, then fixes it with proof or writes a diagnosis |
| Code review | A review with a verdict (request changes or comment, never approve) and line comments anchored to the PR's changed lines, with one-click suggestions |
| PR triage | New PRs (local branches, or open PRs in GitHub mode) are found automatically, checked out at their exact commit and tested |
| On-call first response | Issues from `inbox/` or GitHub are triaged and linked to known bugs; overnight runs roll up into a morning digest |
| *Example run: "reads the diff, runs the tests, flags the risky change, leaves line comments and pushes the trivial fixes itself"* | All of it. Trivial fixes go to Nightshift's own `nightshift/<run>-fixup` branch, and only when they are proven behaviour-identical (same syntax tree, no new test failures). The author's branch is never touched |
| *Trigger: "a pull request opens"* | `watch --github owner/repo` picks up open PRs and posts results back (dry run unless `--publish`); local branches work the same way |

See the [README](README.md) for how to run each of these, and its "For judges" section for the evidence.

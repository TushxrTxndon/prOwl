# How prOwl is built

prOwl is a single Python package, `prowl/`, with no web framework and no agent framework. It owns its loop, so every action the model asks for passes through code we control before anything happens.

## The path of one event

```mermaid
flowchart LR
    subgraph Find work
        S[sentinel.py<br/>tests every new commit,<br/>spots new branches]
        G[github.py<br/>mirrors a repo: PRs, issues,<br/>failed Actions runs]
        I[inbox/<br/>issues and webhooks]
    end
    S --> Q[daemon.py<br/>durable queue,<br/>CI failures first]
    G --> Q
    I --> Q
    Q --> A[agent.py<br/>one action at a time]
    A <--> M[models.py<br/>Anthropic, Claude Code,<br/>Treg, OpenAI-compatible,<br/>or recorded replay]
    A --> GU[guard.py<br/>policy in code]
    GU --> T[tools.py<br/>throwaway copy of the repo,<br/>tests in a no-network sandbox]
    T --> A
    A --> O{exactly one outcome}
    O --> F[fix branch prowl/...<br/>re-tested in a clean checkout]
    O --> R[report: review,<br/>diagnosis or triage]
    O --> H[note for a person]
    F --> P[github.py publish<br/>draft PR, review, comment]
    R --> P
    A -.every record.-> TR[trace.py<br/>signed hash chain,<br/>kill switch epoch]
    TR -.-> D[dashboard.py<br/>walkthrough and monitor]
```

1. **Finding work.** `sentinel.py` runs the tests itself on every new commit of a watched repo, and opens a case when they fail twice (a single failure is recorded as flaky, and nothing is changed). It also notices new branches. `github.py` mirrors a GitHub repo and adds open pull requests, new issues and failed Actions runs. Issues and webhooks can also arrive as files in `inbox/`. A broken commit is one case, whichever of these notices it first.
2. **Queue.** `daemon.py` writes every event to disk before anything runs, claims it atomically, and works CI failures first. A crash or a stop never loses an event, and a model outage puts it back in the queue instead of handing it to a person.
3. **Loop.** `agent.py` gives the model the event and the tools, then runs one action at a time. Each run ends in exactly one outcome. Budgets (steps and dollars), a no-progress rule, and the kill switch are checked in code before every model call and every action.
4. **Guard.** `guard.py` checks every tool call before it runs. Tests and test configuration can't be edited, secret files can't be read, text that looks like a credential can't leave, a fix needs passing tests on the exact code being committed, branches must start with `prowl/`, and on GitHub only four API calls exist: review a PR (never approve), open a draft PR, open an issue, comment on an issue.
5. **Tools.** `tools.py` is the agent's only way to act: read, search, edit, run the tests, compare a PR with its merge base, check who depends on a function (a Graphify code graph), and the four outcomes. It works in a throwaway copy at the exact commit. Test code runs in a Docker container with no network and read-only code, or in a Linux network namespace, never with your secrets.
6. **Verification and delivery.** A proposed fix is re-tested in a clean checkout of its branch before anyone sees it. `github.py` then posts it as a draft PR, a review with line comments, or an issue comment. It journals each action before sending. After restart it checks uncertain branch pushes and draft PRs against the remote and holds unconfirmed actions for inspection.
7. **Record.** `trace.py` writes one JSONL line per decision, action and result. Each line carries the SHA-256 of the line before it and an HMAC signature, so editing, removing or reordering any line is detected by `python -m prowl audit`. The same module holds the kill switch: Stop bumps an epoch that every loop, tool and GitHub write checks, so work in progress is cancelled, not finished.

## What a person sees

| Surface | Module | What it is for |
| --- | --- | --- |
| Walkthrough, `/walkthrough` | `dashboard.py`, `static/walkthrough.*` | Each run as six stages, with what the agent did, why, the evidence, and a replay |
| Monitor, `/` | `dashboard.py`, `static/monitor.*` | Operator desk: all runs, the queue, Stop and Resume, approval before GitHub posts |
| Published site | `site.py` → `docs/site/` | Recorded runs anyone can open, with an in-browser re-check of each trace's hash chain |
| `python -m prowl judge` | `judge.py` | Re-proves the README on your machine for $0 and prints a scorecard against the brief |

## How we know it works

| Check | Module | Runs in CI |
| --- | --- | --- |
| Unit and end-to-end tests with a scripted model | `tests/` | Yes, Linux and Windows |
| Real bugs: ten historical fixes from an external library | `realbugs.py` | Recorded; chains checked by `judge` |
| Crash recovery: SIGKILL the watcher at five points, restart | `crashtest.py` | Run locally with Docker |
| Repeatability: one broken commit, five fresh live runs | `repeat.py` | Recorded; chains checked by `judge` |
| Stop sweep: Stop after every event of a full run | `stopsweep.py` | Run locally with Docker |
| 10 eval scenarios, 7 of them judgment calls, replayed from live recordings | `evals.py`, `scenarios.py` | Yes, through `judge` |
| Kill switch at a real Git commit, with a signed receipt | `kill_demo.py`, `killbench.py` | Yes, through `judge` |
| The Agentware Trap Pack, 20 hostile inputs | `trap.py` | Recorded live; verdicts checked by `judge` |
| Live runs on a real GitHub repository | `tests/live/` | Recorded; chains checked by `judge` |

## Choices we made on purpose

- **Our own loop, not a framework.** Every action passes the guard, and the kill switch can cancel a model call in flight on any backend.
- **Files, not a database.** The queue, memory and traces are plain files, so a judge can read every one of them and a crash loses nothing.
- **Recorded decisions for the offline path.** The model's real decisions are replayed against live Git, tests, guard and verification, so anyone can watch the whole loop work without a key.
- **Never the last step.** prOwl never merges, approves, force-pushes or touches the author's branch. A person always decides.

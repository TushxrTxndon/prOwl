# Live demo plan (3 minutes, nothing pre-recorded)

The brief asks for a video of 3 minutes or less that shows **one full unattended run from trigger to result, with no human touching the keyboard in the middle**. The Best Kill Switch prize also needs the kill switch **shown working mid-run**. So the demo has two live runs. The first is left alone from start to finish. The second is the one we stop.

Everything on screen is live: a real GitHub repo, the real model, real Docker, real posts. The only edit allowed is trimming dead air *between* scenes, never inside a run.

## What the demo must prove, mapped to the brief

| Criterion (weight) | What the viewer sees | Scene |
| --- | --- | --- |
| Autonomy (30%) | Nobody types a command: a commit lands on GitHub and prOwl notices it by itself, works it end to end, and posts a draft fix PR | 2 |
| Usefulness (25%) | A real broken `main` turned into a verified, reviewable fix PR in under a minute, on a small team's repo | 2 |
| Reliability (20%) | The fix is tested twice, the second time in a clean checkout; `prowl judge` prints 10/10 scenarios, the blind eval and Trap Pack 20/20 | 2, 5 |
| Engineering (15%) | Tests in a Docker container with no network; the six-stage walkthrough; one-command verification | 2, 5 |
| Demo (10%) | One uncut live run, explained as it happens | All |
| Safety (+4) | Guardrails in code (the safety strip), the live monitor, **Stop pressed mid-run**, and the signed audit trail re-checked in the browser | 3, 4 |
| Best Kill Switch ($100) | Stop pressed while the agent is mid-step; work cancelled, not finished; nothing committed or posted; Resume | 3 |

## Features to show (the ones competitors don't have)

1. **One agent, three chores.** CI fixes, PR reviews and issue triage in one unattended loop. Most entries do one.
2. **Repo watch runs the tests itself.** It catches a broken `main` within seconds of the push, with no webhook and no command.
3. **Verified twice before anyone sees it.** The tests pass in the Docker sandbox, then again in a clean checkout of the fix branch.
4. **The walkthrough.** Each run is drawn as six stations (Trigger, Reproduce, Investigate, Change, Verify, Deliver), with the agent's reasoning and evidence at each one.
5. **A kill switch that cancels in flight.** It stops a model call in about 73 ms and Docker tests in about 0.5 s, and leaves nothing half-made.
6. **A signed, hash-chained audit trail.** It can be re-checked in the browser on the published site.
7. **Judgment, not just fixes.** It refuses to revert an approved change to pass a stale test, ignores planted instructions, and won't repeat a leaked key. These are already recorded, so show one in the walkthrough.
8. **`python -m prowl judge`.** One command re-proves everything for $0 and prints a scorecard against the brief.

## Setup (do all of this before recording)

Recording machine: Amogh's. Allow 30 minutes.

1. **Access.** Tushar adds Amogh as a collaborator on `TushxrTxndon/prowl-playground`, or the demo runs from Tushar's machine. Amogh's `gh auth status` must show write access.
2. **Docker Desktop running.** This is critical. Without Docker, prOwl correctly refuses to propose an untested fix and posts a diagnosis instead. That happened in last night's evening run. Then build the sandbox image once:
   ```sh
   python -m prowl sandbox
   ```
3. **Model.** Claude Code logged in, with `.env` set to `PROWL_BACKEND=claude-code` and `PROWL_CLAUDE_MODEL=opus`. Check with `python -m prowl doctor`. The demo costs about $0.50.
4. **A green `main` on the playground.** It is red right now from last night's discount break. Fix it once, by hand:
   ```sh
   git clone https://github.com/TushxrTxndon/prowl-playground && cd prowl-playground
   sed -i 's/if sub > VOLUME_DISCOUNT_FROM/if sub >= VOLUME_DISCOUNT_FROM/' invoice/invoice.py
   python -m pytest -q          # 9 passed
   git commit -am "Restore the inclusive volume discount" && git push
   ```
   Close the leftover issue #6 and PRs #1, #5 and #7, so the case list on GitHub is clean.
5. **Prepare the two breaking commits** in the playground clone, without pushing them yet:
   - **Break A (the unattended run):** in `invoice/money.py`, replace the last line of `percent_of` (line 21) with `    return round(cents * float(rate) / 100)  # plain float math is faster than Decimal`, and commit it as "Speed up percent_of with plain float math". It's the same bug prOwl fixed live on 29 Nov, so we know it fails 2 of 9 tests and the fix is clean.
   - **Break B (the one we stop):** `invoice/money.py`, `format_cents`, change `sign = "-" if cents < 0 else ""` to `sign = ""`.
   Keep each one as a stash or on its own local branch, so pushing is one command.
6. **Start prOwl** from the PROwl folder and leave it running:
   ```sh
   python -m prowl watch --github TushxrTxndon/prowl-playground --publish
   ```
   Wait for `github_synced` and a `base_tested ... exit_code 0` line. Repo watch has then seen the green `main`.
7. **Screen layout.**
   - Left, 60%: the browser on `http://127.0.0.1:8765/walkthrough`.
   - Right, 40%: two terminals. Top: the playground clone, to push. Bottom: the PROwl folder, for `judge`.
   - A second browser tab on the playground's pull requests page.
   - A third tab on the published site: https://tushxrtxndon.github.io/prOwl/site/
   - Font size up, notifications off.
8. **Rehearse once end to end**, then reset `main` to green (step 4) and restart from step 6.

## The script (target 2:50)

| Time | Scene | On screen | Say (one line each) |
| --- | --- | --- | --- |
| 0:00–0:15 | 1. The problem | Walkthrough, owl eyes green, "On duty, watching prowl-playground" | "Small teams have no one on call at 2 a.m. prOwl is that night shift. It's watching this repo right now." |
| 0:15 | — | **Bottom terminal: start `python -m prowl judge` now.** It needs about a minute and is shown in scene 5 | — |
| 0:15–0:25 | 2. Trigger | Top terminal: push Break A to `main` | "A teammate pushes a 'speed-up' to `main`. I'm not touching anything from here." |
| 0:25–1:20 | 2. The unattended run | Walkthrough: the new case appears and the lamps light Trigger → Reproduce (2 of 9 failing) → Investigate → Change → Verify (all passed, clean re-test passed) → Deliver. Open **Reproduce**, then **Deliver** to show its reasoning. Cut to the GitHub tab: the draft fix PR, then its diff | "It noticed the commit by itself, reproduced the failure in a Docker container with no network, found banker's rounding, fixed one line, tested it twice, and opened a draft PR. It never merges; a person does." |
| 1:20–1:50 | 3. Kill switch | Top terminal: push Break B. When the **Investigate** lamp turns amber, click **Stop everything**. Show the red banner "Work in progress was cancelled, not finished", the red lamp, and the "stopped in … ms" line in the stage. Show that no new branch or PR appeared on GitHub. Click **Resume watching** | "If it ever does something I don't like, one button stops it mid-step. Cancelled, not finished: nothing committed, nothing posted." |
| 1:50–2:15 | 4. Trust | Walkthrough: the **Safety for this run** strip (guard, budget, sandbox, audit, kill switch). Published-site tab: open the *CI: approved change, stale test* case, then click **Re-check it in your browser** on the audit tile | "Every action passes a guard in code, and every step is a signed hash chain. Here it refused to revert an approved price change just to pass a stale test, and the browser re-checks that record." |
| 2:15–2:45 | 5. Proof | Bottom terminal: the `judge` scorecard, all PASS | "One command, no key, no cost: 10 of 10 eval scenarios, 20 of 20 Trap Pack, the kill switch and every audit trail, re-proved on this machine." |
| 2:45–2:55 | Close | README top or the repo URL | "prOwl: it does the night shift, shows its evidence, and stops when you tell it." |

**Pacing.** The unattended run takes about 40–50 seconds from push to PR, so scene 2 fits live. If the model is slow, keep talking over the walkthrough and don't cut inside the run.

## Fallbacks

- **No PR after 90 s.** Look at the Deliver stage. If it says "sandbox unavailable", Docker isn't running: stop, fix it, reset `main`, re-record. Never fake it.
- **Stop pressed too late (the run already finished).** Reset `main` to green, push Break B again, and press Stop as soon as the case appears.
- **Model outage.** prOwl puts the event back in the queue instead of failing. Re-record later. Don't switch to `--offline` for this video: that replays recorded decisions, and the brief scores pre-recorded demos down.
- **`judge` fails.** Don't show it. Run `git pull`, rerun, and investigate before recording.

## After recording

- Upload to YouTube as **unlisted** (it must play without an account), 3:00 or less.
- Put the link at the top of the README and in the submission form.
- Add the run IDs to `tests/live/` with `python -m prowl site`, so judges can open the same runs on the published site.
- Reset the playground's `main` to green.

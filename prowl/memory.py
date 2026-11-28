"""What prOwl remembers between runs, and the morning digest of what it did overnight."""
import json
import time

from .tools import OUTBOX
from .trace import RUNS, _atomic_write

KNOWLEDGE = RUNS / "knowledge.json"


def _load() -> dict:
    try:
        return json.loads(KNOWLEDGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_knowledge(data: dict) -> None:
    _atomic_write(KNOWLEDGE, json.dumps(data, indent=1))


def record(repo: str, **entry) -> None:
    data = _load()
    data.setdefault(repo, []).append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry})
    data[repo] = data[repo][-200:]
    _save_knowledge(data)


def forget(repo: str) -> None:
    data = _load()
    if data.pop(repo, None) is not None:
        _save_knowledge(data)


def entries(repo: str) -> list[dict]:
    return _load().get(repo, [])


def find(repo: str, signature: str) -> dict | None:
    """Latest run that handled this exact failure signature."""
    return next((e for e in reversed(entries(repo)) if signature and e.get("signature") == signature), None)


def history_line(repo: str, n: int = 3) -> str:
    """A one-line summary of recent outcomes on this repo, given to the agent as context."""
    recent = entries(repo)[-n:]
    if not recent:
        return ""
    parts = [f"{e['t'][5:16]} {e.get('title', '')[:50]} -> {e.get('outcome')}"
             + (f" ({e['branch']}, verified={e.get('verified')})" if e.get("branch") else "") for e in recent]
    return "Recent runs on this repo: " + "; ".join(parts)


def digest(day: str | None = None) -> str:
    """Summarise every run of a day into outbox/digest-<day>.md. No model calls, just the traces."""
    day = day or time.strftime("%Y%m%d")
    rows, outcomes, total = [], [], 0.0
    for d in sorted(RUNS.glob(f"{day}-*")):
        recs = []
        tf = d / "trace.jsonl"
        if tf.exists():
            for l in tf.read_text(encoding="utf-8", errors="replace").splitlines():
                if l.strip():
                    try:
                        recs.append(json.loads(l))
                    except ValueError:
                        continue
        start = next((r for r in recs if r.get("kind") == "run_start"), {})
        end = next((r for r in recs if r.get("kind") == "run_end"), {})
        blocks = sum(r.get("kind") == "guard_block" for r in recs)
        cost = end.get("total_cost_usd", recs[-1].get("cost_usd", 0) if recs else 0)
        total += cost
        title = start.get("event", {}).get("title", "?")
        outcome = end.get("outcome", "running")
        outcomes.append(outcome)
        rows.append(f"| {d.name[9:15]} | {title[:60]} | {outcome} | {blocks} | ${cost:.3f} | "
                    f"`runs/{d.name}` |")
    attention = sum(1 for o in outcomes if o in ("escalated", "running", "backend_error", "error"))
    md = (f"# prOwl digest {day[:4]}-{day[4:6]}-{day[6:]}\n\n{len(rows)} runs, ${total:.2f} spent, "
          f"{attention} need a human.\n\n| Time | Event | Outcome | Guard blocks | Cost | Trace |\n"
          "| --- | --- | --- | --- | --- | --- |\n" + "\n".join(rows) + "\n")
    flaky = []  # caught by the sentinel's re-run: no agent run, no model call, nothing changed
    st = RUNS / "_sentinel" / "trace.jsonl"
    if st.exists():
        for line in st.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("kind") == "flaky_detected" and r.get("t", "").replace("-", "")[:8] == day:
                flaky.append(f"- `{r.get('signature')}` at {r.get('commit')}: failed, then passed on a re-run. "
                             "Nothing was changed; a human should look at the test")
    if flaky:
        md += "\n## Flaky tests\n\n" + "\n".join(flaky) + "\n"
    _atomic_write(OUTBOX / f"digest-{day}.md", md)
    return md

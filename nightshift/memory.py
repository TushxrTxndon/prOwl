"""What Nightshift remembers between runs, and the morning digest of what it did overnight."""
import json
import time

from .tools import OUTBOX
from .trace import RUNS

KNOWLEDGE = RUNS / "knowledge.json"


def _load() -> dict:
    try:
        return json.loads(KNOWLEDGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record(repo: str, **entry) -> None:
    data = _load()
    data.setdefault(repo, []).append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry})
    data[repo] = data[repo][-200:]
    KNOWLEDGE.parent.mkdir(exist_ok=True)
    KNOWLEDGE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def forget(repo: str) -> None:
    data = _load()
    if data.pop(repo, None) is not None:
        KNOWLEDGE.write_text(json.dumps(data, indent=1), encoding="utf-8")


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
    rows, total = [], 0.0
    for d in sorted(RUNS.glob(f"{day}-*")):
        recs = [json.loads(l) for l in (d / "trace.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()] \
            if (d / "trace.jsonl").exists() else []
        start = next((r for r in recs if r["kind"] == "run_start"), {})
        end = next((r for r in recs if r["kind"] == "run_end"), {})
        blocks = sum(r["kind"] == "guard_block" for r in recs)
        cost = end.get("total_cost_usd", recs[-1]["cost_usd"] if recs else 0)
        total += cost
        title = start.get("event", {}).get("title", "?")
        rows.append(f"| {d.name[9:15]} | {title[:60]} | {end.get('outcome', 'running')} | {blocks} | ${cost:.3f} | "
                    f"`runs/{d.name}` |")
    attention = [r for r in rows if "escalated" in r or "running" in r or "backend_error" in r]
    md = (f"# Nightshift digest {day[:4]}-{day[4:6]}-{day[6:]}\n\n{len(rows)} runs, ${total:.2f} spent, "
          f"{len(attention)} need a human.\n\n| Time | Event | Outcome | Guard blocks | Cost | Trace |\n"
          "| --- | --- | --- | --- | --- | --- |\n" + "\n".join(rows) + "\n")
    OUTBOX.mkdir(exist_ok=True)
    (OUTBOX / f"digest-{day}.md").write_text(md, encoding="utf-8")
    return md

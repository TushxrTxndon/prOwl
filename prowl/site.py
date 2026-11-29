"""Publish recorded runs as a static walkthrough, so anyone can open each case without cloning or running anything,
and re-check its hash chain in the browser. Sources: the live GitHub runs in tests/live/traces/ and the newest
live eval round in tests/eval/RESULTS.md."""
import json
import re
import shutil
from pathlib import Path

from .dashboard import PAGES, WEB_ASSETS, WEB_POLICY, summarize
from .presentation import review_overview
from .trace import ROOT, verify_trace

LIVE = ROOT / "tests" / "live" / "traces"
EVAL = ROOT / "tests" / "eval"
KILL = ROOT / "tests" / "kill" / "traces"
OUT = ROOT / "docs" / "site"


def _newest_eval_round() -> list[tuple[Path, str]]:
    """(trace dir, scenario name) for each row of the newest round in tests/eval/RESULTS.md."""
    text = (EVAL / "RESULTS.md").read_text(encoding="utf-8") if (EVAL / "RESULTS.md").exists() else ""
    m = re.search(r"\n## .*?(?=\n## |\Z)", text, re.S)
    rows = re.findall(r"^\| \d+ \| ([^|]+?) \|.*\(traces/([^/)]+)/trace\.jsonl\)", m.group(0), re.M) if m else []
    names = {"ci_failure": "Demo: CI failure", "pull_request": "Demo: risky PR", "issue": "Demo: issue"}
    return [(EVAL / "traces" / run, names.get(label, label)) for label, run in rows]


def _detail(d: Path) -> dict:
    trace = (d / "trace.jsonl").read_text(encoding="utf-8")
    recs = [json.loads(l) for l in trace.splitlines() if l.strip()]
    box = d / "outbox"
    files = {f.name: f.read_text(encoding="utf-8", errors="replace")[:100_000]
             for f in sorted(box.glob("*")) if f.is_file() and f.suffix != ".json"} if box.is_dir() else {}
    gh = json.loads((box / "github.json").read_text(encoding="utf-8")) if (box / "github.json").is_file() else []
    return {"summary": summarize(d.name, recs), "records": recs, "outbox": files,
            "github_actions": gh if isinstance(gh, list) else [], "publishing": False,
            "chain": verify_trace(trace, d.name, chain_only=True), "review_overview": review_overview(box, recs)}


def build_site(out: Path = OUT, sources: list[Path] | None = None) -> int:
    if sources is not None:
        items = [(d, "") for d in sources]
    else:
        items = [(d, "Live on GitHub") for d in sorted(LIVE.glob("*"), reverse=True) if d.is_dir()]
        items += [(d, "Stop verification") for d in sorted(KILL.glob("*"), reverse=True) if (d / "receipt.json").is_file()]
        items += _newest_eval_round()
    if (out / "data").exists():
        shutil.rmtree(out / "data")  # only what this builds: never the whole folder it is pointed at
    (out / "data" / "runs").mkdir(parents=True)
    (out / "data" / "traces").mkdir(parents=True)
    runs = []
    for d, group in items:
        if not (d / "trace.jsonl").is_file():
            continue
        detail = _detail(d)
        detail["summary"]["group"] = group  # shown in the case list: what this run was
        (out / "data" / "runs" / f"{d.name}.json").write_text(json.dumps(detail, default=str), encoding="utf-8")
        shutil.copyfile(d / "trace.jsonl", out / "data" / "traces" / f"{d.name}.jsonl")  # byte for byte: the browser re-hashes it
        runs.append(detail["summary"])
    killbench = {}
    kb_path = ROOT / "tests" / "kill" / "RESULTS.md"
    if kb_path.is_file():
        kb_text = kb_path.read_text(encoding="utf-8")
        for key, label in (("model_ms", "waiting on a model reply"), ("host_ms", "running the test suite on the host"),
                           ("docker_ms", "running the tests in Docker")):
            if match := re.search(rf"\|\s*{re.escape(label)}[^|]*\|\s*(\d+)\s*ms\s*\|", kb_text):
                killbench[key] = int(match.group(1))
    state = {"static": True, "runs": runs, "pending": [], "sentinel": [], "killed": False,
             "watcher": {"alive": False}, **({"killbench": killbench} if {"model_ms", "host_ms"} <= killbench.keys() else {})}
    (out / "data" / "state.json").write_text(json.dumps(state, default=str), encoding="utf-8")
    for asset in WEB_ASSETS.keys() - {"monitor.js"}:
        shutil.copyfile(PAGES["/walkthrough"].with_name(asset), out / asset)
    html = PAGES["/walkthrough"].read_text(encoding="utf-8")
    markers = f'<meta name="prowl-static" content="1">\n<meta http-equiv="Content-Security-Policy" content="{WEB_POLICY}">'
    html = html.replace('<meta name="prowl-token" content="">', markers, 1)
    html = html.replace(
        '<nav><a id="monitor-link" href="/">Open the full monitor</a><button class="kill" id="stop" type="button">Stop everything</button></nav>',
        '<nav><span class="pill" title="Run locally with python -m prowl demo for the live monitor and Stop button">Static walkthrough (read-only)</span></nav>',
        1,
    )
    (out / "index.html").write_text(html, encoding="utf-8", newline="\n")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return len(runs)

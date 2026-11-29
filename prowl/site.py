"""Publish recorded runs as a static walkthrough, so anyone can open each case without cloning or running anything,
and re-check its hash chain in the browser. Sources: the live GitHub runs in tests/live/traces/ and the newest
live eval round in tests/eval/RESULTS.md."""
import json
import re
import shutil
from pathlib import Path

from .dashboard import PAGES, WEB_ASSETS, WEB_POLICY, summarize
from .presentation import review_overview
from .trace import ROOT, verify_chain

LIVE = ROOT / "tests" / "live" / "traces"
EVAL = ROOT / "tests" / "eval"
OUT = ROOT / "docs" / "site"


def _newest_eval_round() -> list[tuple[Path, str]]:
    """(trace dir, scenario name) for each row of the newest round in tests/eval/RESULTS.md."""
    text = (EVAL / "RESULTS.md").read_text(encoding="utf-8") if (EVAL / "RESULTS.md").exists() else ""
    m = re.search(r"\n## .*?(?=\n## |\Z)", text, re.S)
    rows = re.findall(r"^\| \d+ \| ([^|]+?) \|.*\(traces/([^/)]+)/trace\.jsonl\)", m.group(0), re.M) if m else []
    names = {"ci_failure": "Demo: CI failure", "pull_request": "Demo: risky PR", "issue": "Demo: issue"}
    return [(EVAL / "traces" / run, names.get(label, label)) for label, run in rows]


def _detail(d: Path) -> dict:
    recs = [json.loads(l) for l in (d / "trace.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    box = d / "outbox"
    files = {f.name: f.read_text(encoding="utf-8", errors="replace")[:100_000]
             for f in sorted(box.glob("*")) if f.is_file() and f.suffix != ".json"} if box.is_dir() else {}
    gh = json.loads((box / "github.json").read_text(encoding="utf-8")) if (box / "github.json").is_file() else []
    return {"summary": summarize(d.name, recs), "records": recs, "outbox": files,
            "github_actions": gh if isinstance(gh, list) else [], "publishing": False,
            "chain": verify_chain(d / "trace.jsonl", d.name), "review_overview": review_overview(box, recs)}


def build_site(out: Path = OUT, sources: list[Path] | None = None) -> int:
    items = ([(d, "") for d in sources] if sources is not None else
             [(d, "Live on GitHub") for d in sorted((p for p in LIVE.glob("*") if p.is_dir()), reverse=True)] + _newest_eval_round())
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
    state = {"static": True, "runs": runs, "pending": [], "sentinel": [], "killed": False, "watcher": {"alive": False}}
    (out / "data" / "state.json").write_text(json.dumps(state, default=str), encoding="utf-8")
    for asset in WEB_ASSETS.keys() - {"monitor.js"}:
        shutil.copyfile(PAGES["/walkthrough"].with_name(asset), out / asset)
    html = PAGES["/walkthrough"].read_text(encoding="utf-8")
    markers = f'<meta name="prowl-static" content="1">\n<meta http-equiv="Content-Security-Policy" content="{WEB_POLICY}">'
    (out / "index.html").write_text(html.replace('<meta name="prowl-token" content="">', markers, 1),
                                   encoding="utf-8", newline="\n")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return len(runs)

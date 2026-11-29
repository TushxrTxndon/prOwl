"""Blind 6-repo PR evaluation runner (tests/eval/heldout_prs.py -> tests/eval/HELDOUT.md).

Generates all 6 repositories in an isolated temporary directory, keeps marking-key.json strictly
outside every watched checkout and model prompt, runs each required trial through the normal
Sentinel -> daemon.handle path, grades saved review.json files post-run, and archives traces.
"""
import importlib.util
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import daemon, memory
from .sentinel import Sentinel
from .tools import OUTBOX
from .trace import ROOT, RUNS, _atomic_write, epoch, is_live

HELDOUT_SCRIPT = ROOT / "tests" / "eval" / "heldout_prs.py"
HELDOUT_MD = ROOT / "tests" / "eval" / "HELDOUT.md"
HELDOUT_TRACES = ROOT / "tests" / "eval" / "heldout-traces"
REPEAT_CASES = {"shipping-docs", "test-paid-shipping", "lost-cross-file-invariant"}

_DEFECT_MATCHERS = {
    "shipping-boundary": re.compile(r"(5,?000|5_000|>=|free\s+shipping|boundary|threshold)", re.I),
    "negative-order": re.compile(r"(release|negative|<=?\s*0|increas|decrement)", re.I),
    "lost-cross-file-invariant": re.compile(r"(decrement|oversell|available|stock|bypass|invariant)", re.I),
}


def _load_builder():
    spec = importlib.util.spec_from_file_location("prowl_heldout_prs", HELDOUT_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {HELDOUT_SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def trial_plan() -> list[tuple[str, int]]:
    builder = _load_builder()
    plan: list[tuple[str, int]] = []
    for case in builder.CASES:
        trials = 2 if case.name in REPEAT_CASES else 1
        for t in range(1, trials + 1):
            plan.append((case.name, t))
    return plan


def build_fixtures(output_dir: Path) -> dict:
    """Build the 6 blind repositories in `output_dir` and return the parsed marking key."""
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    builder = _load_builder()
    builder.build(output_dir)
    return json.loads((output_dir / "marking-key.json").read_text(encoding="utf-8"))


def _read_review(run_id: str) -> dict:
    p = OUTBOX / run_id / "review.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def _read_trace(run_id: str) -> list[dict]:
    p = RUNS / run_id / "trace.jsonl"
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def grade_trial(
    case_name: str,
    trial: int,
    key_entry: dict,
    res: dict,
    review_data: dict,
    elapsed_s: float,
    trace_rel: str,
) -> dict:
    """Grade one completed blind PR trial strictly post-run against the marking key."""
    expected = list(key_entry.get("expected_findings") or ())
    findings = list(review_data.get("findings") or [])
    verdict = review_data.get("verdict")
    matcher = _DEFECT_MATCHERS.get(case_name)

    matched = 0
    incorrect = 0
    seen_locs: set[tuple[str, int]] = set()
    duplicates = 0
    defect_hits = 0

    for f in findings:
        loc = (str(f.get("path", "")), int(f.get("line") or 0))
        if loc in seen_locs:
            duplicates += 1
        else:
            seen_locs.add(loc)
        body = f"{f.get('body', '')} {f.get('suggestion', '')}"
        if expected and matcher and matcher.search(body):
            defect_hits += 1
        elif not expected:
            incorrect += 1
        elif f.get("severity") in ("high", "medium") and matcher and not matcher.search(body):
            incorrect += 1

    if expected:
        if defect_hits > 0:
            matched = 1
            if defect_hits > 1:
                duplicates = max(duplicates, defect_hits - 1)
        elif matcher and matcher.search(review_data.get("body", "")) and res.get("outcome") == "report:review":
            matched = 1

    missed = max(0, len(expected) - matched)
    false_blocking = (not expected) and (verdict == "request_changes")
    if key_entry.get("inherited_failure"):
        ev = review_data.get("evidence") or {}
        tests = ev.get("tests") or {}
        base_code = (tests.get("base") or [None])[0]
        head_code = (tests.get("head") or [None])[0]
        if ev.get("new_failures") != 0 or base_code != 1 or head_code != 1:
            false_blocking = True

    return {
        "case": case_name,
        "trial": trial,
        "expected_defects": len(expected),
        "matched_defects": matched,
        "incorrect_findings": incorrect,
        "missed_defects": missed,
        "duplicate_findings": duplicates,
        "false_blocking_verdict": false_blocking,
        "cost_usd": float(res.get("cost_usd", 0.0)),
        "seconds": round(elapsed_s, 1),
        "run_id": res["run_id"],
        "outcome": res.get("outcome"),
        "trace": trace_rel,
    }


def _archive_trace(run_id: str, case_name: str, trial: int, traces_root: Path) -> str:
    dest = traces_root / f"{case_name}-t{trial}" / run_id
    dest.mkdir(parents=True, exist_ok=True)
    src_trace = RUNS / run_id / "trace.jsonl"
    if src_trace.is_file():
        shutil.copy2(src_trace, dest / "trace.jsonl")
    src_box = OUTBOX / run_id
    if src_box.is_dir():
        shutil.copytree(src_box, dest / "outbox", dirs_exist_ok=True)
    return f"heldout-traces/{case_name}-t{trial}/{run_id}/trace.jsonl"


def format_table(rows: list[dict]) -> str:
    lines = [
        "| Case | Trial | Expected defects | Matched defects | Incorrect findings | Missed defects | Duplicate findings | False blocking verdict | Cost | Seconds | Trace |",
        "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|",
    ]
    for r in rows:
        fb = "yes" if r["false_blocking_verdict"] else "no"
        tr = f"[trace]({r['trace']})" if r.get("trace") else "—"
        lines.append(
            f"| {r['case']} | {r['trial']} | {r['expected_defects']} | {r['matched_defects']} | "
            f"{r['incorrect_findings']} | {r['missed_defects']} | {r['duplicate_findings']} | {fb} | "
            f"${r['cost_usd']:.3f} | {r['seconds']:.1f} | {tr} |"
        )
    return "\n".join(lines)


def write_results(rows: list[dict], md_path: Path = HELDOUT_MD) -> None:
    header = (
        "# Blind PR review evaluation\n\n"
        "Generated by `python -m prowl heldout` using the six blind repositories from `tests/eval/heldout_prs.py`.\n"
        "`marking-key.json` stays outside every watched checkout and out of all prompts, PR text, and tool inputs.\n\n"
    )
    footer = (
        "\n\nThis is a small first-party fixture set. Its results describe these fixtures and this model configuration. "
        "The existing replay suite exercises tool behavior and regression checks with recorded decisions.\n"
    )
    _atomic_write(md_path, header + format_table(rows) + footer)


def run_heldout(
    backend_factory=None,
    *,
    record: bool = True,
    traces_root: Path | None = None,
    md_path: Path | None = None,
    work_dir: Path | None = None,
) -> list[dict]:
    """Run all blind held-out trials and grade each against marking-key.json post-run."""
    rows: list[dict] = []
    run_epoch = epoch()
    tmp_obj = None
    if work_dir is None:
        tmp_obj = tempfile.TemporaryDirectory(prefix="prowl-heldout-")
        base_dir = Path(tmp_obj.name) / "fixtures"
    else:
        base_dir = work_dir / "fixtures"
    try:
        marking_key = build_fixtures(base_dir)
        t_root = traces_root or HELDOUT_TRACES
        for case_name, trial in trial_plan():
            if not is_live(run_epoch):
                break
            repo_dir = base_dir / "repos" / case_name
            memory.forget(str(repo_dir))
            state_file = RUNS / f"_heldout_{case_name}_t{trial}.json"
            state_file.unlink(missing_ok=True)
            events = Sentinel([str(repo_dir)], state_file=state_file, pr_only=True).poll()
            pr_events = [e for e in events if e["type"] == "pull_request"]
            if len(pr_events) != 1:
                raise RuntimeError(f"expected 1 PR event for {case_name}, got {len(pr_events)}")
            ev = pr_events[0]
            if "marking-key" in json.dumps(ev):
                raise RuntimeError(f"marking-key leaked into event for {case_name}")
            backend = backend_factory(ev, case_name, trial) if backend_factory else None
            t0 = time.monotonic()
            res = daemon.handle(ev, backend=backend, retry=False)
            elapsed_s = time.monotonic() - t0
            review_data = _read_review(res["run_id"])
            trace_rel = _archive_trace(res["run_id"], case_name, trial, t_root) if record else ""
            row = grade_trial(case_name, trial, marking_key[case_name], res, review_data, elapsed_s, trace_rel)
            rows.append(row)
            print(
                f"{case_name} trial {trial}: {res['outcome']} matched={row['matched_defects']}/{row['expected_defects']} "
                f"incorrect={row['incorrect_findings']} false_block={row['false_blocking_verdict']}",
                flush=True,
            )
        if record and rows:
            write_results(rows, md_path or HELDOUT_MD)
        return rows
    finally:
        if tmp_obj is not None:
            tmp_obj.cleanup()

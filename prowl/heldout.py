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

# Conservative rubric for the three planted defects. Require an anchored finding at
# the changed file and both the triggering condition and its consequence.
_DEFECT_RULES = {
    "shipping-boundary": ("pricing.py", r"5[,_]?000|\$50\b", r"charg|free shipping|shipping fee"),
    "negative-order": ("stock.py", r"negative|<=?\s*0|non.positive", r"increas|grow|add|reserv"),
    "lost-cross-file-invariant": ("checkout.py", r"decrement|stock guard|available stock|inventory check",
                                  r"oversell|over.sell|negative|more.*(?:available|stock)"),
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
    rule = _DEFECT_RULES.get(case_name)
    completed = res.get("outcome") == "report:review" and verdict in {"request_changes", "comment", "approve"}
    seen: set[tuple[str, int, str]] = set()
    duplicates = 0
    defect_hits = 0
    unmatched = 0
    for finding in findings:
        path = finding.get("path", "")
        body = str(finding.get("body", ""))
        key = (path, finding.get("line", 0), " ".join(body.casefold().split()))
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        if (completed and expected and rule and path == rule[0] and finding.get("anchored") is True
                and all(re.search(pattern, body, re.I) for pattern in rule[1:])):
            defect_hits += 1
        else:
            unmatched += 1

    matched = int(defect_hits > 0)
    duplicates += max(0, defect_hits - 1)
    missed = max(0, len(expected) - matched)
    false_blocking = not expected and verdict == "request_changes"
    verdict_ok = completed and (verdict == "request_changes" if expected else not false_blocking)
    comparison_ok = None
    if key_entry.get("inherited_failure"):
        evidence = review_data.get("evidence") or {}
        tests = evidence.get("tests") or {}
        base_code = (tests.get("base") or [None])[0]
        head_code = (tests.get("head") or [None])[0]
        comparison_ok = evidence.get("new_failures") == 0 and base_code == head_code == 1

    return {
        "case": case_name,
        "trial": trial,
        "expected_defects": len(expected),
        "matched_defects": matched,
        "unmatched_findings": unmatched,
        "verdict_ok": verdict_ok,
        "comparison_ok": comparison_ok,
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


def summarize_metrics(rows: list[dict]) -> dict:
    """Compute aggregate TP/FP/FN, Precision, Recall, False-Blocking Rate, and Verdict Accuracy."""
    tp = sum(int(r.get("matched_defects", 0)) for r in rows)
    fp = sum(int(r.get("unmatched_findings", 0)) for r in rows)
    fn = sum(int(r.get("missed_defects", 0)) for r in rows)
    duplicates = sum(int(r.get("duplicate_findings", 0)) for r in rows)
    verdict_ok = sum(1 for r in rows if r.get("verdict_ok"))
    clean_trials = [r for r in rows if not r.get("expected_defects")]
    false_blocks = sum(1 for r in clean_trials if r.get("false_blocking_verdict"))
    precision = tp / (tp + fp) if (tp + fp) else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    false_blocking_rate = false_blocks / len(clean_trials) if clean_trials else 0.0
    verdict_accuracy = verdict_ok / len(rows) if rows else 0.0
    return {
        "trials": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "duplicates": duplicates,
        "precision": precision,
        "recall": recall,
        "false_blocking_rate": false_blocking_rate,
        "verdict_accuracy": verdict_accuracy,
        "total_cost_usd": sum(float(r.get("cost_usd", 0.0)) for r in rows),
    }


def format_table(rows: list[dict]) -> str:
    lines = [
        "| Case | Trial | Expected defects | Matched defects | Unmatched findings | Missed defects | Duplicates | Verdict | Inherited failure | Cost | Seconds | Trace |",
        "|---|---:|---:|---:|---:|---:|---:|---|---|---:|---:|---|",
    ]
    for r in rows:
        verdict = ("correct" if r["verdict_ok"] else "false block" if r["false_blocking_verdict"] else "missed or incomplete")
        comparison = "—" if r["comparison_ok"] is None else "correct" if r["comparison_ok"] else "missing or incorrect"
        tr = f"[trace]({r['trace']})" if r.get("trace") else "—"
        lines.append(
            f"| {r['case']} | {r['trial']} | {r['expected_defects']} | {r['matched_defects']} | "
            f"{r['unmatched_findings']} | {r['missed_defects']} | {r['duplicate_findings']} | {verdict} | {comparison} | "
            f"${r['cost_usd']:.3f} | {r['seconds']:.1f} | {tr} |"
        )
    return "\n".join(lines)


def write_results(rows: list[dict], md_path: Path = HELDOUT_MD) -> None:
    configurations = sorted({r.get("backend", "unknown backend") for r in rows})
    summary = summarize_metrics(rows)
    header = (
        "# Blind PR review evaluation\n\n"
        "Generated by `python -m prowl heldout` using the six blind repositories from `tests/eval/heldout_prs.py`.\n"
        f"Backend and model — {', '.join(configurations)}.\n"
        "`marking-key.json` stays outside every watched checkout and out of all prompts, PR text, and tool inputs.\n"
        "The grader uses the changed-file anchor and the stated trigger and consequence to flag likely matches. "
        "Review unmatched findings and likely matches against the linked traces before treating the result as a quality score.\n\n"
        f"**Summary ({summary['trials']} trials):** TP={summary['tp']}, FP={summary['fp']}, FN={summary['fn']}, "
        f"Duplicates={summary['duplicates']} · Precision={summary['precision']:.0%} · Recall={summary['recall']:.0%} · "
        f"False-blocking rate={summary['false_blocking_rate']:.0%} · Verdict accuracy={summary['verdict_accuracy']:.0%} · "
        f"Cost=${summary['total_cost_usd']:.3f}\n\n"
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
            start = next((r for r in _read_trace(res["run_id"]) if r.get("kind") == "run_start"), {})
            row["backend"] = " · ".join(str(start[key]) for key in ("backend", "model") if start.get(key)) or "unknown backend"
            rows.append(row)
            print(
                f"{case_name} trial {trial}: {res['outcome']} matched={row['matched_defects']}/{row['expected_defects']} "
                f"unmatched={row['unmatched_findings']} verdict_ok={row['verdict_ok']} comparison_ok={row['comparison_ok']}",
                flush=True,
            )
        if record and rows:
            write_results(rows, md_path or HELDOUT_MD)
        return rows
    finally:
        if tmp_obj is not None:
            tmp_obj.cleanup()

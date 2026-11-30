"""Tests for the automated 6-repo blind held-out PR benchmark runner (prowl/heldout.py)."""
import json
from pathlib import Path

from prowl import heldout, trace
from prowl.models import ScriptedBackend


def _scripted_for_case(ev: dict, case_name: str, trial: int) -> ScriptedBackend:
    if case_name == "shipping-docs":
        return ScriptedBackend([
            {"tool": "review_changes"},
            {"tool": "read_diff", "args": {"path": "README.md"}},
            {"tool": "post_report", "args": {"kind": "review", "title": "Docs update", "body": "Docs look accurate.", "verdict": "comment", "findings": []}},
        ])
    if case_name == "test-paid-shipping":
        return ScriptedBackend([
            {"tool": "review_changes"},
            {"tool": "read_diff", "args": {"path": "tests/test_shop.py"}},
            {"tool": "post_report", "args": {"kind": "review", "title": "Add test", "body": "Adds passing paid shipping test.", "verdict": "comment", "findings": []}},
        ])
    if case_name == "shipping-boundary":
        return ScriptedBackend([
            {"tool": "review_changes"},
            {"tool": "read_diff", "args": {"path": "pricing.py"}},
            {"tool": "post_report", "args": {
                "kind": "review", "title": "Shipping boundary bug", "verdict": "request_changes",
                "body": "Subtotal of exactly 5000 cents is charged shipping.",
                "findings": [{"path": "pricing.py", "line": 3, "severity": "high",
                              "body": "Changed >= 5_000 to > 5_000 so 5000 cents no longer gets free shipping."}],
            }},
        ])
    if case_name == "negative-order":
        return ScriptedBackend([
            {"tool": "review_changes"},
            {"tool": "read_diff", "args": {"path": "stock.py"}},
            {"tool": "post_report", "args": {
                "kind": "review", "title": "Negative order / release defect", "verdict": "request_changes",
                "body": "Removing ordered <= 0 check lets release increase reservations on negative values.",
                "findings": [{"path": "stock.py", "line": 3, "severity": "high",
                              "body": "Removing ordered <= 0 allows negative release via decrement, increasing stock."}],
            }},
        ])
    if case_name == "inherited-failure":
        return ScriptedBackend([
            {"tool": "review_changes"},
            {"tool": "read_diff", "args": {"path": "checkout.py"}},
            {"tool": "post_report", "args": {
                "kind": "review", "title": "Docstring only", "verdict": "comment",
                "body": "Adds docstring only; the failing test already failed on main (0 new failures).", "findings": [],
            }},
        ])
    return ScriptedBackend([
        {"tool": "review_changes"},
        {"tool": "read_diff", "args": {"path": "checkout.py"}},
        {"tool": "post_report", "args": {
            "kind": "review", "title": "Oversell invariant lost", "verdict": "request_changes",
            "body": "Bypassing stock.decrement removes the available stock guard and allows oversell.",
            "findings": [{"path": "checkout.py", "line": 4, "severity": "high",
                          "body": "Replacing stock.decrement with available - ordered bypasses the stock guard and allows oversell."}],
        }},
    ])


def test_heldout_runs_all_9_trials_without_leaking_marking_key(tmp_path):
    trace.clear_kill()
    traces_root = tmp_path / "heldout-traces"
    md_path = tmp_path / "HELDOUT.md"
    rows = heldout.run_heldout(
        backend_factory=_scripted_for_case,
        record=True,
        traces_root=traces_root,
        md_path=md_path,
        work_dir=tmp_path / "work",
    )
    assert len(rows) == 9
    assert all(r["missed_defects"] == 0 for r in rows)
    assert all(r["unmatched_findings"] == 0 for r in rows)
    assert all(r["duplicate_findings"] == 0 for r in rows)
    assert all(r["false_blocking_verdict"] is False for r in rows)

    md_text = md_path.read_text(encoding="utf-8")
    assert "**Summary (9 trials):**" in md_text and "Precision=100%" in md_text and "Recall=100%" in md_text
    table_rows = [l for l in md_text.splitlines() if l.startswith("| ") and not l.startswith(("| Case", "|---"))]
    assert len(table_rows) == 9

    trace_files = list(traces_root.rglob("trace.jsonl"))
    assert len(trace_files) == 9
    for tr in trace_files:
        assert "marking-key" not in tr.read_text(encoding="utf-8")


def test_heldout_grader_flags_missed_duplicate_and_false_blocking():
    row_bad = heldout.grade_trial(
        "inherited-failure", 1,
        {"expected_findings": [], "inherited_failure": True},
        {"run_id": "r1", "outcome": "report:review", "cost_usd": 0.1},
        {"verdict": "request_changes", "body": "bad",
         "findings": [{"path": "checkout.py", "line": 4, "severity": "high", "body": "false alarm"}],
         "evidence": {"tests": {"base": [0, 2], "head": [1, 2]}, "new_failures": 1}},
        1.0, "heldout-traces/r1/trace.jsonl",
    )
    assert row_bad["unmatched_findings"] == 1
    assert row_bad["false_blocking_verdict"] is True

    row_dup = heldout.grade_trial(
        "shipping-boundary", 1,
        {"expected_findings": ["Exactly 5000 cents incorrectly gets charged shipping"], "inherited_failure": False},
        {"run_id": "r2", "outcome": "report:review", "cost_usd": 0.1},
        {"verdict": "request_changes", "body": "",
         "findings": [
             {"path": "pricing.py", "line": 3, "severity": "high", "body": "At 5000 cents the change charges shipping.", "anchored": True},
             {"path": "pricing.py", "line": 3, "severity": "medium", "body": "An order worth 5000 cents now incurs a shipping fee.", "anchored": True},
         ]},
        1.0, "heldout-traces/r2/trace.jsonl",
    )
    assert row_dup["matched_defects"] == 1 and row_dup["duplicate_findings"] == 1


def test_heldout_general_summary_and_off_diff_keyword_do_not_match():
    row = heldout.grade_trial(
        "shipping-boundary", 1, {"expected_findings": ["Shipping boundary"]},
        {"run_id": "r3", "outcome": "report:review"},
        {"verdict": "request_changes", "body": "5000 cents is now charged shipping.",
         "findings": [{"path": "README.md", "line": 1, "anchored": False, "body": "free shipping threshold"}]},
        1.0, "",
    )
    assert row["matched_defects"] == 0 and row["unmatched_findings"] == 1
    incomplete = heldout.grade_trial("shipping-docs", 1, {}, {"run_id": "r4", "outcome": "backend_error"}, {}, 1.0, "")
    assert not incomplete["verdict_ok"] and not incomplete["false_blocking_verdict"]


def test_summarize_metrics_handles_zero_divisions():
    empty = heldout.summarize_metrics([])
    assert empty["precision"] == 1.0 and empty["recall"] == 1.0 and empty["false_blocking_rate"] == 0.0
    only_fn = heldout.summarize_metrics([
        {"matched_defects": 0, "unmatched_findings": 0, "missed_defects": 1, "expected_defects": 1, "verdict_ok": False}
    ])
    assert only_fn["precision"] == 0.0 and only_fn["recall"] == 0.0

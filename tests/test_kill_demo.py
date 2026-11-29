"""Tests for zero-mock kill_demo and real-socket killbench."""
import json
import pathlib
import subprocess
import sys

from prowl import killbench, trace


def test_kill_demo_has_zero_mock_imports_and_matches_receipt_schema():
    hits = [str(p) for p in pathlib.Path("prowl").rglob("*.py") if "unittest.mock" in p.read_text(encoding="utf-8")]
    assert not hits, f"Mock imports in production code: {hits}"

    proc = subprocess.run([sys.executable, "-m", "prowl", "demo-kill"], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    start = proc.stdout.index("{\n")
    end = proc.stdout.rindex("\n}") + 2
    receipt = json.loads(proc.stdout[start:end])
    assert receipt["commit_guard"] == "KILLED"
    assert receipt["publish_guard_after_resume"] == "STALE_EPOCH"
    assert receipt["audit"] == "intact [signed]"
    assert receipt["git_commits"] == 0
    assert receipt["branches_committed"] == 0
    assert receipt["github_writes"] == 0
    assert receipt["drafts_written"] == 0
    assert receipt["epochs"]["start"] < receipt["epochs"]["stop"] < receipt["epochs"]["resume"]
    assert isinstance(receipt["stopped_after_ms"], int) and receipt["stopped_after_ms"] >= 0


def test_killbench_aborts_real_loopback_http_socket(tmp_path):
    trace.clear_kill()
    try:
        ms, outcome, closed = killbench._model_wait(tmp_path, verify_socket=True)
        assert outcome == "killed"
        assert closed is True
        assert ms < 2000
    finally:
        trace.clear_kill()

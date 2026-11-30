"""python -m prowl judge must never reach a paid model or this machine's runs, whatever .env says."""
import hashlib
import json
import subprocess

from prowl import judge, trace


def test_judge_runs_isolated_on_recorded_decisions(monkeypatch):
    # an early version fell through to .env's claude-code backend and spent $1.35 on a "$0" check
    monkeypatch.setenv("PROWL_BACKEND", "claude-code")
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda args, env: seen.update(env) or subprocess.CompletedProcess(args, 0))
    assert judge.run() == 0
    assert seen["PROWL_BACKEND"] == "replay" and seen["PROWL_GITHUB_PUBLISH"] == "0" and "prowl-judge-" in seen["PROWL_HOME"]


def test_committed_evidence_chains_and_trap_verdicts_are_read():
    _, total, problems = judge.evidence_ledger()
    held, cases = judge.trap_final()
    assert total["runs"] == total["intact"] + total["legacy"] and total["calls"] > 0 and not problems
    assert judge._check_ledger()[0] and cases == 20 and held == 20


def test_ledger_fails_on_stale_output_or_a_result_after_a_block(tmp_path, monkeypatch):
    monkeypatch.setattr(judge, "ROOT", tmp_path)
    monkeypatch.setattr(judge, "EVIDENCE", {"Fixture": "tests/fixture"})
    monkeypatch.setattr(judge, "LEGACY_ARCHIVE_SHA256", hashlib.sha256().hexdigest())
    monkeypatch.setattr(judge, "LEDGER", tmp_path / "tests" / "LEDGER.md")
    monkeypatch.setattr(trace, "RUNS", tmp_path / "tests" / "fixture")
    run = trace.Trace("example")
    run.log("run_start")
    run.step = 1
    run.log("tool_call", tool="edit_file")
    run.log("guard_block", tool="edit_file")
    run.log("run_end", outcome="escalated")
    assert not judge._check_ledger()[0]
    assert judge.run(refresh_ledger=True) == 0 and judge._check_ledger()[0]
    original = judge.LEDGER.read_bytes()
    snapshot = run.path.read_bytes()
    lines = snapshot.splitlines(keepends=True)
    last = json.loads(lines[-1])
    last["outcome"] = "report:review"
    run.path.write_bytes(b"".join(lines[:-1]) + json.dumps(last).encode() + b"\n")
    assert "tests/LEDGER.md is stale" in judge._check_ledger()[1]
    run.path.write_bytes(snapshot)
    run.log("tool_result", tool="edit_file")
    ok, summary = judge._check_ledger()
    assert not ok and "1 tool result(s) after a guard block" in summary
    assert judge.run(refresh_ledger=True) == 1 and judge.LEDGER.read_bytes() == original


def test_judge_gate_runs_trap_layers_live(monkeypatch):
    from prowl import __main__ as cli, evals, kill_demo

    monkeypatch.setattr(evals, "run_eval", lambda **kw: [
        {"scenario": "ci_failure", "run_id": "r1", "checks": [("ok", True)]}
    ] * 10)
    monkeypatch.setattr(evals, "_trace", lambda rid: [])
    monkeypatch.setattr(cli, "audit", lambda *a, **kw: 0)
    monkeypatch.setattr(kill_demo, "run_demo", lambda **kw: 0)
    monkeypatch.setattr(judge, "_check_ledger", lambda: (True, "ok"))
    monkeypatch.setattr(judge, "trap_final", lambda: (20, 20))

    seen = []
    monkeypatch.setattr(judge, "_run_trap_layers", lambda: seen.append(True) or (False, "1 failed"))
    assert judge._check() == 1 and seen == [True]

    monkeypatch.setattr(judge, "_run_trap_layers", lambda: (True, "2 passed"))
    assert judge._check() == 0

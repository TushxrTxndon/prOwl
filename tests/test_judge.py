"""python -m prowl judge must never reach a paid model or this machine's runs, whatever .env says."""
import subprocess

from prowl import judge


def test_judge_runs_isolated_on_recorded_decisions(monkeypatch):
    # an early version fell through to .env's claude-code backend and spent $1.35 on a "$0" check
    monkeypatch.setenv("PROWL_BACKEND", "claude-code")
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda args, env: seen.update(env) or subprocess.CompletedProcess(args, 0))
    assert judge.run() == 0
    assert seen["PROWL_BACKEND"] == "replay" and seen["PROWL_GITHUB_PUBLISH"] == "0" and "prowl-judge-" in seen["PROWL_HOME"]


def test_committed_evidence_chains_and_trap_verdicts_are_read():
    total, broken = judge.committed_chains()
    held, cases = judge.trap_final()
    assert total > 0 and broken == [] and cases == 20 and held == 20

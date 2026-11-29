"""python -m prowl judge must never reach a paid model, whatever .env says."""
import os

from prowl import judge


def test_judge_replays_recorded_decisions_even_with_a_live_backend_configured(monkeypatch):
    # first version fell through to .env's claude-code backend and spent $1.35 on a "$0" check
    monkeypatch.setenv("PROWL_BACKEND", "claude-code")
    seen = []
    monkeypatch.setattr(judge, "run_eval", lambda **kw: seen.append(os.environ["PROWL_BACKEND"]) or [])
    monkeypatch.setattr(judge, "_kill_proof", lambda: {"ok": False})
    assert judge.run_judge() == 1 and seen == ["replay"]

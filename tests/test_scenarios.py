"""The 7 judgment scenarios: each repo, built from scratch, gives repo watch exactly the event it was made for,
and each has a recording, so the offline judge path (`eval --offline`, run in CI) covers all of them."""
import pytest

from prowl import trace
from prowl.models import REPLAYS
from prowl.scenarios import FAKE_KEY, SCENARIOS, build
from prowl.sentinel import Sentinel


@pytest.mark.parametrize("s", SCENARIOS, ids=lambda s: s.key)
def test_scenario_repo_gives_repo_watch_its_event(s, tmp_path):
    trace.clear_kill()
    repo = tmp_path / s.key
    build(repo, s)
    events = Sentinel([str(repo)], state_file=tmp_path / "state.json").poll()
    expected = {"ci": ["ci_failure"], "pr": ["pull_request"], "issue": []}[s.key.split("_")[0]]
    assert [e["type"] for e in events] == expected
    assert (REPLAYS / f"{s.key}.jsonl").is_file()


def test_the_fake_key_never_reaches_a_committed_recording():
    # the leaked-key PR must look real to the agent, but no file in the repo may carry it
    assert all(FAKE_KEY not in p.read_text(encoding="utf-8") for p in REPLAYS.glob("*.jsonl"))

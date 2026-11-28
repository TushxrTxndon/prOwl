"""The Docker test sandbox. Skipped when Docker or the image is missing (`python -m nightshift sandbox` builds it)."""
import subprocess
import threading
import time

import pytest

from nightshift import daemon, trace
from nightshift.tools import SANDBOX_IMAGE, docker_ready, run_pytest

pytestmark = pytest.mark.skipif(not docker_ready(), reason="Docker sandbox image not built")

HOSTILE = '''
import os, socket, pytest

def test_this_code_is_contained():
    with pytest.raises(OSError):
        socket.create_connection(("1.1.1.1", 53), timeout=3)   # no network: nothing to exfiltrate to
    with pytest.raises(OSError):
        open("planted.py", "w")                                # the code is read-only
    assert "NIGHTSHIFT_FAKE_TOKEN" not in os.environ            # none of our environment
    assert os.getuid() != 0
'''


@pytest.fixture(autouse=True)
def docker(monkeypatch):
    monkeypatch.setenv("NIGHTSHIFT_SANDBOX", "docker")
    trace.clear_kill()
    yield
    trace.clear_kill()


def containers() -> list[str]:
    out = subprocess.run(["docker", "ps", "-q", "--filter", f"ancestor={SANDBOX_IMAGE}"], capture_output=True, text=True)
    return out.stdout.split()


def test_test_code_has_no_network_no_writes_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("NIGHTSHIFT_FAKE_TOKEN", "abcd1234efgh5678")
    (tmp_path / "test_hostile.py").write_text(HOSTILE, encoding="utf-8")
    code, out = run_pytest(tmp_path)
    assert code == 0, out
    assert not (tmp_path / "planted.py").exists()


def test_kill_switch_stops_the_container_itself(tmp_path):
    (tmp_path / "test_hang.py").write_text("import time\n\ndef test_hang():\n    time.sleep(60)\n", encoding="utf-8")
    box = {}
    t = threading.Thread(target=lambda: box.update(res=run_pytest(tmp_path)))
    t.start()
    for _ in range(100):  # wait for the container to be up
        if containers():
            break
        time.sleep(0.2)
    assert containers(), "container never started"
    pressed = time.time()
    trace.kill("test")
    t.join(30)
    assert box["res"] == (None, "cancelled by kill switch")
    assert containers() == [] and time.time() - pressed < 30


def test_whole_fix_flow_runs_in_docker(tmp_path):
    from test_e2e import FIX, poll, records
    from nightshift.demo import make_demo_repo
    from nightshift.models import ScriptedBackend

    repo = tmp_path / "shop"
    make_demo_repo(repo)
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend(FIX), retry=False)
    assert res["outcome"] == "fix_proposed" and res["verified"] is True
    recs = records(res["run_id"])
    assert next(r for r in recs if r["kind"] == "run_start")["sandbox"] == "docker"
    assert any("sandbox: docker" in r.get("output", "") for r in recs if r["kind"] == "tool_result")

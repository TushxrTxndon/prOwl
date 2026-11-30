"""The Docker test sandbox. Skipped when Docker or the image is missing (`python -m prowl sandbox` builds it)."""
import subprocess
import threading
import time
import uuid

import pytest

from prowl import daemon, trace
from prowl.tools import docker_ready, run_pytest

requires_docker = pytest.mark.skipif(not docker_ready(), reason="Docker sandbox image not built")

HOSTILE = '''
import os, socket, pytest

def test_this_code_is_contained():
    with pytest.raises(OSError):
        socket.create_connection(("1.1.1.1", 53), timeout=3)   # no network: nothing to exfiltrate to
    with pytest.raises(OSError):
        open("planted.py", "w")                                # the code is read-only
    assert "PROWL_FAKE_TOKEN" not in os.environ            # none of our environment
    assert os.getuid() != 0
'''


@pytest.fixture(autouse=True)
def docker(monkeypatch):
    monkeypatch.setenv("PROWL_SANDBOX", "docker")
    trace.clear_kill()
    yield
    trace.clear_kill()


def test_base_image_only_ignores_repository_dependency_manifests(tmp_path, monkeypatch):
    from prowl import tools

    monkeypatch.setenv("PROWL_SANDBOX_BASE_IMAGE_ONLY", "1")
    (tmp_path / "requirements.txt").write_text("example-dependency\n", encoding="utf-8")
    command, _ = tools._test_command(tmp_path, tmp_path, trusted_base=tmp_path)
    assert tools.SANDBOX_IMAGE in command
    assert "--network=none" in command and "--read-only" in command


@requires_docker
def test_test_code_has_no_network_no_writes_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("PROWL_FAKE_TOKEN", "abcd1234efgh5678")
    (tmp_path / "test_hostile.py").write_text(HOSTILE, encoding="utf-8")
    code, out = run_pytest(tmp_path)
    assert code == 0, out
    assert not (tmp_path / "planted.py").exists()


@requires_docker
def test_kill_switch_stops_the_container_itself(tmp_path, monkeypatch):
    prefix = f"prowl-stop-test-{uuid.uuid4().hex[:8]}-"
    monkeypatch.setenv("PROWL_TEST_CONTAINER_PREFIX", prefix)

    def containers(*, all_states=False):
        args = ["docker", "ps", "-q", "--filter", f"name={prefix}"]
        if all_states:
            args.append("--all")
        return subprocess.check_output(args, text=True).split()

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
    assert containers(all_states=True) == [] and time.time() - pressed < 30


@requires_docker
def test_whole_fix_flow_runs_in_docker(tmp_path):
    from test_e2e import FIX, poll, records
    from prowl.demo import make_demo_repo
    from prowl.models import ScriptedBackend

    repo = tmp_path / "shop"
    make_demo_repo(repo)
    ci = next(e for e in poll(repo, tmp_path) if e["type"] == "ci_failure")
    res = daemon.handle(ci, ScriptedBackend(FIX), retry=False)
    assert res["outcome"] == "fix_proposed" and res["verified"] is True
    recs = records(res["run_id"])
    assert next(r for r in recs if r["kind"] == "run_start")["sandbox"] == "docker"
    assert any("sandbox: docker" in r.get("output", "") for r in recs if r["kind"] == "tool_result")


@requires_docker
def test_docker_exit_125_from_test_code_is_reported_as_failure_not_unavailable(tmp_path):
    (tmp_path / "test_exit125.py").write_text("import os\n\ndef test_boom():\n    os._exit(125)\n", encoding="utf-8")
    code, out = run_pytest(tmp_path)
    assert code == 125 and not out.startswith("sandbox unavailable")


@requires_docker
def test_a_pyproject_repo_gets_its_dependencies_in_the_container(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "app"\nversion = "0.1.0"\ndependencies = ["six==1.16.0"]\n'
                                             '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n',
                                             encoding="utf-8")
    (tmp_path / "test_dep.py").write_text("import six\n\ndef test_six():\n    assert six.PY3\n", encoding="utf-8")
    from prowl.tools import _run_suite
    code, out, ran, _ = _run_suite(tmp_path, trusted_base=tmp_path)
    assert code == 0 and ran == 1, out


def test_extract_trusted_lockfiles_includes_package_json(tmp_path):
    from prowl.tools import _extract_trusted_lockfiles, _lockfile_spec

    repo = tmp_path / "node-repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@x.invalid"]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    (repo / "package.json").write_text('{"name": "app", "scripts": {"test": "node --test"}}', encoding="utf-8")
    (repo / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    subprocess.run([*git, "add", "package.json", "package-lock.json"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    ref = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()

    extracted = _extract_trusted_lockfiles(repo, ref, tmp_path / "deps")
    assert extracted is not None
    assert (extracted / "package.json").is_file() and (extracted / "package-lock.json").is_file()
    tag, files = _lockfile_spec(extracted)
    assert tag.startswith("prowl-env:") and {"package.json", "package-lock.json"} <= set(files)


def test_ensure_image_error_raises_and_node_go_parsers(tmp_path, monkeypatch):
    import prowl.tools as t

    (tmp_path / "requirements.txt").write_text("requests==2.32.3\n", encoding="utf-8")
    monkeypatch.setattr(t, "image_present", lambda tag: (_ for _ in ()).throw(OSError("docker down")))
    with pytest.raises(t.ImageUnavailable, match="could not check test image"):
        t._ensure_image(tmp_path)

    node_out = "✔ passes\n✖ fails on empty cart (1.42ms)\nℹ tests 4\nℹ pass 3\nℹ fail 1\nℹ skipped 1\n"
    assert t.tests_ran(node_out) == 3
    assert t.failed_tests(node_out) == {"fails on empty cart"}

    jest_out = "  ● Cart > rejects negative quantity\nTests:       1 failed, 2 passed, 3 total\n"
    assert t.tests_ran(jest_out) == 3
    assert t.failed_tests(jest_out) == {"Cart > rejects negative quantity"}

    vitest_out = " Test Files  1 passed (1)\n      Tests  2 passed (2)\n"
    assert t.tests_ran(vitest_out) == 2

    go_out = "=== RUN   TestAdd\n--- PASS: TestAdd (0.00s)\n=== RUN   TestSub\n--- FAIL: TestSub (0.01s)\nFAIL\texample.com/calc\t0.012s\n"
    assert t.tests_ran(go_out) == 2
    assert t.failed_tests(go_out) == {"TestSub"}

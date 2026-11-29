"""Measure the kill switch: time from pressing stop until the work has really stopped, in three states.

Runs in its own PROWL_HOME (the CLI re-runs itself there), so it can never stop a watcher that is running for real.
Results go to tests/kill/RESULTS.md.
"""
import json
import os
import socket
import statistics
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import agent, tools
from .demo import make_demo_repo
from .models import OpenAIBackend
from .trace import ROOT, clear_kill, kill

RESULTS = ROOT / "tests" / "kill" / "RESULTS.md"
HANG = (
    "import pathlib, time\n\n"
    "def test_hang():\n"
    "    try:\n"
    "        pathlib.Path('hang.ready').write_text('1', encoding='utf-8')\n"
    "    except OSError:\n"
    "        pass\n"
    "    time.sleep(120)\n"
)


def _model_wait(tmp: Path, *, verify_socket: bool = False) -> tuple[float, str] | tuple[float, str, bool]:
    """The agent is waiting on a real loopback TCP HTTP reply that would take 30 s."""
    repo = tmp / "shop"
    if not repo.exists():
        make_demo_repo(repo)
    entered = threading.Event()
    socket_closed = threading.Event()
    server_done = threading.Event()

    class SlowModelHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            if length:
                self.rfile.read(length)
            entered.set()
            self.connection.settimeout(0.05)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not server_done.is_set():
                try:
                    peek = self.connection.recv(1, socket.MSG_PEEK)
                    if peek == b"":
                        socket_closed.set()
                        return
                except socket.timeout:
                    continue
                except OSError:
                    socket_closed.set()
                    return
            if not server_done.is_set():
                body = b'{"choices":[{"message":{"content":"done"}}]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowModelHandler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    try:
        event = {"type": "issue", "repo": str(repo), "title": "killbench", "body": "measure the stop"}
        backend = OpenAIBackend("", "gpt-4o", agent.SYSTEM, tools.active_tools(), base_url=f"http://127.0.0.1:{port}/v1")
        box = {}
        th = threading.Thread(target=lambda: box.update(res=agent.run(event, backend)), daemon=True)
        th.start()
        if not entered.wait(30):
            raise RuntimeError("loopback HTTP server did not receive the model request")
        t0 = time.perf_counter()
        kill("killbench")
        th.join(20)
        closed = socket_closed.wait(1.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        outcome = box.get("res", {}).get("outcome", "still running")
        if not closed and outcome == "killed":
            outcome = "killed (socket still open)"
        return (elapsed_ms, outcome, closed) if verify_socket else (elapsed_ms, outcome)
    finally:
        server_done.set()
        server.shutdown()
        server.server_close()


def _containers(prefix: str, *, all_states: bool = False) -> list[str]:
    args = ["docker", "ps", "-q", "--filter", f"name={prefix}"]
    if all_states:
        args.append("--all")
    return subprocess.check_output(args, text=True, timeout=10).split()


def _tests(tmp: Path, mode: str) -> tuple[float, str]:
    """The test suite is running (a test that would hang for 120 s); in Docker, until the container is gone."""
    d = tmp / f"hang-{mode}"
    d.mkdir(exist_ok=True)
    ready_file = d / "hang.ready"
    ready_file.unlink(missing_ok=True)
    (d / "test_hang.py").write_text(HANG, encoding="utf-8")
    prefix = f"prowl-kb-{uuid.uuid4().hex[:6]}-"
    old_prefix = os.environ.get("PROWL_TEST_CONTAINER_PREFIX")
    if mode == "docker":
        os.environ["PROWL_TEST_CONTAINER_PREFIX"] = prefix
    box = {}
    th = threading.Thread(target=lambda: box.update(res=tools.run_pytest(d)), daemon=True)
    th.start()
    try:
        deadline = time.monotonic() + 60
        while th.is_alive() and time.monotonic() < deadline:
            if (_containers(prefix) if mode == "docker" else ready_file.exists()):
                break
            time.sleep(0.02)
        else:
            kill("killbench could not start the test")
            th.join(30)
            raise RuntimeError(f"The {mode} test workload did not reach the measurement boundary.")
        t0 = time.perf_counter()
        kill("killbench")
        th.join(30)
        if mode == "docker":
            if _containers(prefix, all_states=True):
                raise RuntimeError("The Docker test container still exists after cancellation.")
        res = box.get("res", (None, "still running"))
        return (time.perf_counter() - t0) * 1000, res[1]
    finally:
        if th.is_alive():
            kill("killbench cleanup")
            th.join(30)
        ready_file.unlink(missing_ok=True)
        if old_prefix is None:
            os.environ.pop("PROWL_TEST_CONTAINER_PREFIX", None)
        else:
            os.environ["PROWL_TEST_CONTAINER_PREFIX"] = old_prefix


def run(rounds: int, tmp: Path) -> list[dict]:
    scenarios = [("waiting on a model reply (30 s loopback HTTP call)", lambda: _model_wait(tmp), "killed"),
                 ("running the test suite on the host", lambda: _tests(tmp, "host"), "cancelled by kill switch")]
    if tools.docker_ready():
        scenarios.append(("running the tests in Docker, until the container is gone", lambda: _tests(tmp, "docker"),
                          "cancelled by kill switch"))
    rows = []
    for name, measure, expected in scenarios:
        os.environ["PROWL_SANDBOX"] = "docker" if "Docker" in name else "host"
        ms = []
        try:
            for _ in range(rounds):
                clear_kill()
                duration, outcome = measure()
                if outcome != expected:
                    raise RuntimeError(f"Could not confirm stop while {name}: {outcome}")
                ms.append(duration)
        finally:
            clear_kill()
        rows.append({"state": name, "median": statistics.median(ms), "min": min(ms), "max": max(ms), "rounds": rounds,
                     "result": expected})
        print(f"{name}: median {rows[-1]['median']:.0f} ms (min {rows[-1]['min']:.0f}, max {rows[-1]['max']:.0f})", flush=True)
    return rows


def write(rows: list[dict]) -> None:
    import datetime
    import platform
    lines = ["# Kill switch: measured stop times", "",
             "Generated by `python -m prowl killbench`. Each time runs from pressing stop (`kill()`, what the monitor's "
             "button and `prowl kill` call) until the work has really stopped: the agent run has returned (and closed its "
             "open HTTP TCP socket), the test process tree is killed, and in Docker the container is gone. Nothing is cut "
             "short artificially: the loopback HTTP model call would hold for 30 s and the test for 120 s.", "",
             "The HTTP measurement waits for both the agent and the server's socket-close signal. The Docker measurement "
             "includes a daemon query confirming the named container is absent, including stopped containers.", "",
             f"Measured {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC on "
             f"{platform.system()} {platform.release()}, Python {platform.python_version()}.", "",
             "| State when stop is pressed | Median | Min | Max | Rounds | Ended as |", "| --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        lines.append(f"| {r['state']} | {r['median']:.0f} ms | {r['min']:.0f} ms | {r['max']:.0f} ms | {r['rounds']} | {r['result']} |")
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"written": str(RESULTS.relative_to(ROOT))}), flush=True)

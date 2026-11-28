import os
import tempfile

# Before prowl is imported: tests get their own runs/, outbox/ and kill switch,
# so they can never stop (or be stopped by) a real watcher running on this machine.
os.environ["PROWL_HOME"] = tempfile.mkdtemp(prefix="prowl-test-")
for var in ("ANTHROPIC_API_KEY", "TREG_TOKEN"):
    os.environ.pop(var, None)
os.environ["PROWL_BACKEND"] = "none"  # tests pass a scripted backend; never fall through to a real model
os.environ["PROWL_SANDBOX"] = "host"  # fast and Docker-free; test_sandbox.py and test_offline.py cover the sandboxes

import os
import tempfile

# Before nightshift is imported: tests get their own runs/, outbox/ and kill switch,
# so they can never stop (or be stopped by) a real watcher running on this machine.
os.environ["NIGHTSHIFT_HOME"] = tempfile.mkdtemp(prefix="nightshift-test-")
for var in ("ANTHROPIC_API_KEY", "TREG_TOKEN"):
    os.environ.pop(var, None)
os.environ["NIGHTSHIFT_BACKEND"] = "none"  # tests pass a scripted backend; never fall through to a real model
os.environ["NIGHTSHIFT_SANDBOX"] = "host"  # fast and Docker-free; tests/test_sandbox.py covers Docker

import os
import tempfile

# Before prowl is imported: tests get their own runs/, outbox/ and kill switch,
# so they can never stop (or be stopped by) a real watcher running on this machine.
os.environ["PROWL_HOME"] = tempfile.mkdtemp(prefix="prowl-test-")
for var in (
    "ANTHROPIC_API_KEY",
    "TREG_TOKEN",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
    "PROWL_OPENAI_BASE_URL",
    "PROWL_OPENAI_MODEL",
    "PROWL_OPENAI_MODE",
    "PROWL_NOTIFY_WEBHOOK",
    "PROWL_SANDBOX_STRICT",
    "PROWL_GITHUB_PUBLISH",
    "PROWL_GITHUB_HITL",
    "PROWL_TRACE_KEY",
):
    os.environ.pop(var, None)
os.environ["PROWL_BACKEND"] = "none"  # tests pass a scripted backend; never fall through to a real model
os.environ["PROWL_SANDBOX"] = "host"  # fast and Docker-free; test_sandbox.py and test_offline.py cover the sandboxes

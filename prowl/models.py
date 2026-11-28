"""Model backends. The agent loop only sees Reply objects; each backend speaks its provider's format.

- AnthropicBackend: Claude Messages API with native tool use and a large context.
- TregBackend: Claude through Treg's DataForSEO route. No native tool use and every field is capped at
  500 chars, so the model answers with one JSON action per call and carries a short `notes` memory forward.
- ScriptedBackend: plays fixed or recorded actions. Used by the tests and for replaying a recorded run.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import weakref
from dataclasses import dataclass, field
from pathlib import Path

from .trace import cost_of, killed


@dataclass
class Call:
    id: str
    name: str
    input: dict


@dataclass
class Reply:
    calls: list
    stop: str = "end_turn"  # end_turn | tool_use | pause_turn | refusal | max_tokens | invalid
    text: str = ""
    thinking: str = ""
    cost: float = 0.0
    usage: dict = field(default_factory=dict)
    served_by: str = ""


class BackendError(Exception):
    """The provider failed, not the task. Retryable unless `fatal` (bad credentials, empty balance, bad model)."""

    def __init__(self, msg: str, fatal: bool = False):
        super().__init__(msg)
        self.fatal = fatal


class NoRecording(BackendError):
    """Offline replay mode has no recorded decisions for this event."""


def clip(text: str, n: int) -> str:
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def clip_bytes(text: str, n: int) -> str:
    """Fit text into n UTF-8 bytes. DataForSEO's 500 'character' limits are measured in bytes (probed:
    500 chars ending in '…' = 502 bytes is rejected with 40501)."""
    raw = str(text).encode("utf-8")
    if len(raw) <= n:
        return str(text)
    return raw[: n - 3].decode("utf-8", "ignore") + "..."


# --------------------------------------------------------------------------------------------- Anthropic
class AnthropicBackend:
    name = "anthropic"
    compact = False
    obs_limit = 12_000
    FALLBACK_MODELS = {"claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5"}

    def __init__(self, model: str, effort: str, system: str, tools: list):
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model, self.effort, self.system, self.tools = model, effort, system, tools

    def start(self, task: str, event_view: str, run_id: str) -> None:
        self.messages = [{"role": "user", "content": f"{event_view}\n\n{task}"}]

    def next(self) -> Reply | None:
        a = self._anthropic
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if self.model in self.FALLBACK_MODELS else {}
        try:
            with self.client.beta.messages.stream(
                model=self.model, max_tokens=32000, system=self.system, tools=self.tools, messages=self.messages,
                thinking={"type": "adaptive", "display": "summarized"}, output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"}, **extra,
            ) as stream:
                for _ in stream:
                    if killed():
                        return None  # leaving the with-block closes the connection mid-generation
                msg = stream.get_final_message()
        except (a.AuthenticationError, a.PermissionDeniedError, a.NotFoundError, a.BadRequestError) as e:
            raise BackendError(f"anthropic: {type(e).__name__}: {e}", fatal=True)
        except a.APIError as e:
            raise BackendError(f"anthropic: {type(e).__name__}: {e}")
        self.messages.append({"role": "assistant", "content": msg.content})
        u = msg.usage
        return Reply(
            calls=[Call(b.id, b.name, b.input) for b in msg.content if b.type == "tool_use"],
            stop=msg.stop_reason, served_by=msg.model, cost=cost_of(msg.model or self.model, u),  # a fallback may serve another model
            text=" ".join(b.text for b in msg.content if b.type == "text"),
            thinking=" ".join(b.thinking for b in msg.content if b.type == "thinking" and b.thinking),
            usage={"in": u.input_tokens, "out": u.output_tokens, "cache_read": u.cache_read_input_tokens},
        )

    def observe(self, results: list) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": out, **({"is_error": True} if err else {})}
            for c, out, err in results]})


# --------------------------------------------------------------------------------------------- Treg
def http_post(url: str, headers: dict, body: bytes, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def parse_action(text: str):
    """First JSON object in the text that names a tool. Returns (obj, args) or (None, None)."""
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = dec.raw_decode(text[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("tool"), str):
            args = obj.get("args")
            return obj, args if isinstance(args, dict) else {}
    return None, None


def compact_action(name: str, args: dict) -> str:
    """How an action is remembered in the 500-char history slots: long arguments are shortened."""
    return json.dumps({"tool": name, "args": {k: clip(v, 120) if isinstance(v, str) else v for k, v in args.items()}})


def json_protocol(tools: list) -> str:
    """Appended to the system prompt for backends without native tool calling."""
    def arg(name: str, spec: dict) -> str:  # allowed values and shapes, as the native schema has them
        if "enum" in spec:
            return f"{name}: {'|'.join(spec['enum'])}"
        if spec.get("type") == "array" and "properties" in spec.get("items", {}):
            return f"{name}: [{{{', '.join(arg(k, v) for k, v in spec['items']['properties'].items())}}}]"
        return name

    lines = [f"- {t['name']}({', '.join(arg(k, v) for k, v in t['input_schema']['properties'].items())}): {t['description']}"
             for t in tools]
    return ("\n\nYou have no native tools. Act by replying with exactly one JSON object and nothing else:\n"
            '{"notes": "<your working memory, max 600 chars>", "tool": "<name>", "args": {...}}\n'
            "Older steps may be shortened in later turns, so keep the facts you need in notes.\nTools:\n" + "\n".join(lines))


class JsonActionBackend:
    """For models without native tool calling: one JSON action per reply, with a `notes` field as memory.
    Subclasses implement _ask(), which sends the conversation and returns (text, cost, usage, served_by)."""
    compact = True
    notes_limit = 300

    def start(self, task: str, event_view: str, run_id: str) -> None:
        self.task, self.run_id, self.notes, self.step = task, run_id, "", 0
        # the event arrives as the result of a first read_event, so it is paged like any other tool output
        self.history = [{"action": compact_action("read_event", {"offset": 0}), "obs": event_view}]

    def _ask(self):
        raise NotImplementedError

    def next(self) -> Reply | None:
        self.step += 1
        got = self._ask()
        if got is None:
            return None
        text, cost, usage, served_by = got
        obj, args = parse_action(text)
        if obj is None:
            self.history.append({"action": clip(text or "(empty reply)", 300), "obs": None})
            return Reply([], stop="invalid", text=text, cost=cost, usage=usage, served_by=served_by)
        if obj.get("notes"):
            self.notes = clip(obj["notes"], self.notes_limit)
        self.history.append({"action": compact_action(obj["tool"], args), "obs": None})
        return Reply([Call(f"t{self.step}", obj["tool"], args)], stop="tool_use", text=text, cost=cost,
                     usage=usage, served_by=served_by)

    def observe(self, results: list) -> None:
        call, out, err = results[0]
        self.history[-1]["obs"] = ("ERROR: " if err else "") + out


class TregBackend(JsonActionBackend):
    name = "treg"
    obs_limit = 380  # tool output must fit a 500-char message slot
    URL = "https://treg.to/call/dataforseo.x.ai-optimization-claude-llm-responses-live"
    RETRYABLE = {429, 500, 502, 503, 504}
    backoff = (2, 6, 10)  # seconds between attempts
    # Probed live: 499 bytes accepted, 500 bytes rejected (40501). Keep a margin.
    FIELD_BYTES = 490

    def __init__(self, token: str, model: str, system: str, transport=http_post,
                 max_output_tokens: int = 2000, max_call_cost: float = 0.50):
        if len(system.encode("utf-8")) >= 500:
            raise ValueError(f"system prompt is {len(system.encode('utf-8'))} bytes; this route allows under 500")
        self.token, self.model, self.system, self.transport = token, model, system, transport
        self.max_output_tokens, self.max_call_cost = max_output_tokens, max_call_cost

    def request_body(self) -> list:
        F = self.FIELD_BYTES
        msg0 = clip_bytes(f"TASK: {self.task}\nNOTES: {self.notes or '-'}\n"
                          "Older steps drop out of view; keep key facts in notes.", F)
        chain = [{"role": "user", "message": msg0}]
        recent = self.history[-5:]
        for h in recent[:-1]:
            chain += [{"role": "ai", "message": clip_bytes(h["action"], F)}, {"role": "user", "message": clip_bytes(h["obs"], F)}]
        chain.append({"role": "ai", "message": clip_bytes(recent[-1]["action"], F)})
        prompt = clip_bytes(recent[-1]["obs"], F - 25) + "\nNext: one JSON action."
        return [{"model_name": self.model, "system_message": self.system, "message_chain": chain,
                 "user_prompt": prompt, "max_output_tokens": self.max_output_tokens, "temperature": 0.2}]

    def _send(self, body: bytes, headers: dict):
        err = None
        for attempt in range(3):
            box = {}

            def work():
                try:
                    box["r"] = self.transport(self.URL, headers, body, 150)
                except Exception as e:  # network errors and timeouts: retry
                    box["e"] = e

            th = threading.Thread(target=work, daemon=True)
            th.start()
            while th.is_alive():
                if killed():
                    return None  # abandon the in-flight call; its answer is never used
                th.join(0.2)
            if "r" in box and box["r"][0] not in self.RETRYABLE:
                return box["r"]
            err = box.get("e") or f"HTTP {box['r'][0]}"
            for _ in range(int(self.backoff[attempt] / 0.2)):  # kill-aware sleep
                if killed():
                    return None
                time.sleep(0.2)
        raise BackendError(f"treg: no answer after 3 attempts ({err})")

    def _ask(self):
        headers = {"X-Treg-Token": self.token, "Content-Type": "application/json",
                   "Idempotency-Key": f"{self.run_id}-{self.step}", "X-Treg-Route-Max-Cost": str(self.max_call_cost)}
        resp = self._send(json.dumps(self.request_body()).encode(), headers)
        if resp is None:
            return None
        status, hdrs, raw = resp
        if status >= 400:  # retryable codes were already retried in _send; the rest need a human (key, balance)
            raise BackendError(f"treg HTTP {status}: {clip(raw.decode('utf-8', 'replace'), 300)}", fatal=True)
        try:
            task = json.loads(raw)["tasks"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            raise BackendError(f"treg: unexpected body {clip(raw.decode('utf-8', 'replace'), 200)}")
        code = task.get("status_code")
        if code != 20000:
            raise BackendError(f"dataforseo {code}: {task.get('status_message')}", fatal=str(code).startswith("4"))
        result = (task.get("result") or [{}])[0]
        text = "".join(s.get("text", "") for it in result.get("items") or [] if it.get("type") == "message"
                       for s in it.get("sections") or [] if s.get("type") == "text")
        micro = hdrs.get("x-treg-cost-micro")
        cost = int(micro) / 1e6 if micro else float(task.get("cost") or 0)
        usage = {"in": result.get("input_tokens"), "out": result.get("output_tokens")}
        return text, cost, usage, result.get("model_name", self.model)


# --------------------------------------------------------------------------------------------- Claude Code
SESSION_VARS = re.compile(r"^(CLAUDECODE|CLAUDE_CODE_\w+|CLAUDE_PID|CLAUDE_AGENT_SDK_VERSION)$")


def find_claude() -> str | None:
    """The real Claude Code binary. npm's .cmd/.ps1 shims are skipped so no argument passes through cmd.exe."""
    if os.getenv("PROWL_CLAUDE_BIN"):
        return os.environ["PROWL_CLAUDE_BIN"]
    exe = shutil.which("claude.exe") or shutil.which("claude")
    if exe and os.name == "nt" and not exe.lower().endswith(".exe"):
        real = Path(exe).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        return str(real) if real.exists() else None
    return exe


class ClaudeCodeBackend(JsonActionBackend):
    """Runs each step through the user's own Claude Code in headless mode (`claude -p`).
    Its built-in tools, hooks, plugins, MCP servers and settings are all switched off: the model can only
    answer with an action, and every action still goes through our tools and guard."""
    name = "claude-code"
    compact = False
    obs_limit = 6000
    notes_limit = 600
    TIMEOUT_S = 300

    def __init__(self, binary: str, model: str, system: str, max_call_cost: float = 0.50):
        self.binary, self.model, self.system, self.max_call_cost = binary, model, system, max_call_cost

    def start(self, task: str, event_view: str, run_id: str) -> None:
        super().start(task, event_view, run_id)
        self.dir = Path(tempfile.mkdtemp(prefix="prowl-cc-"))  # empty cwd: nothing to read even if a tool slipped through
        weakref.finalize(self, shutil.rmtree, self.dir, True)  # removed when the run's backend goes away, or at exit
        (self.dir / "system.txt").write_text(self.system, encoding="utf-8")

    def prompt(self) -> str:
        parts = [f"TASK:\n{self.task}", f"YOUR NOTES: {self.notes or '(none yet)'}", ""]
        n = len(self.history)
        for i, h in enumerate(self.history):
            obs = h["obs"] if i >= n - 8 else clip(h["obs"], 300)  # recent steps in full, older ones shortened
            parts.append(f"STEP {i} ACTION: {h['action']}\nSTEP {i} RESULT:\n{obs}\n")
        parts.append("Reply with your next action as one JSON object.")
        return "\n".join(parts)

    def _ask(self):
        from .tools import _kill_tree

        cmd = [self.binary, "-p", "--output-format", "json", "--tools", "", "--no-session-persistence",
               "--strict-mcp-config", "--setting-sources", "", "--settings", '{"disableAllHooks":true}',
               "--system-prompt-file", str(self.dir / "system.txt"), "--model", self.model,
               "--max-budget-usd", str(self.max_call_cost)]
        env = {k: v for k, v in os.environ.items() if not SESSION_VARS.match(k)}  # a fresh session, not a nested one
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        try:
            proc = subprocess.Popen(cmd, cwd=self.dir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", **kw)
        except OSError as e:
            raise BackendError(f"claude-code: cannot start {self.binary}: {e}", fatal=True)
        box = {}
        th = threading.Thread(target=lambda: box.update(out=proc.communicate(self.prompt())), daemon=True)
        th.start()
        deadline = time.time() + self.TIMEOUT_S
        while th.is_alive():
            if killed():
                _kill_tree(proc)
                return None
            if time.time() > deadline:
                _kill_tree(proc)
                raise BackendError(f"claude-code: no answer within {self.TIMEOUT_S}s")
            th.join(0.2)
        stdout, stderr = box["out"]
        try:
            d = json.loads(stdout)
        except ValueError:
            raise BackendError(f"claude-code: unexpected output {clip(stdout or stderr, 300)}")
        if d.get("is_error"):
            msg = str(d.get("result"))
            # not logged in / usage limit hit: retrying soon will not help, so stop and keep the events
            raise BackendError(f"claude-code: {msg}", fatal=any(w in msg.lower() for w in ("login", "limit", "credit", "auth")))
        u = d.get("usage") or {}
        usage = {"in": u.get("input_tokens"), "out": u.get("output_tokens"), "cache_read": u.get("cache_read_input_tokens")}
        served = next(iter(d.get("modelUsage") or {}), self.model)
        return str(d.get("result") or ""), float(d.get("total_cost_usd") or 0), usage, served


# --------------------------------------------------------------------------------------------- Scripted
class ScriptedBackend:
    """Plays a fixed list of actions: {"tool", "args"} dicts, {"kill": True} to pull the kill switch
    while a call is pending, or {"say": text} to end the turn. Used for tests and recorded replays."""
    name = "scripted"
    compact = False
    obs_limit = 12_000
    model = "scripted"

    def __init__(self, steps: list[dict]):
        self.steps, self.seen = steps, []

    @classmethod
    def from_trace(cls, path: Path) -> "ScriptedBackend":
        """Replay the model's recorded decisions against live tools: the guard, tests and git all run for real."""
        steps, recorded = [], "?"
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["kind"] == "run_start":
                recorded = f"{rec.get('backend')} {rec.get('model')}"
            if rec["kind"] == "model":
                calls = rec.get("tool_calls", [])
                steps += [{"tool": c["tool"], "args": c["input"],  # the recorded reasoning travels with its action
                           **({"text": rec.get("text", ""), "thinking": rec.get("thinking", "")} if i == 0 else {})}
                          for i, c in enumerate(calls)]
        b = cls(steps)
        b.name, b.model = "replay", f"recorded {recorded}"
        return b


    def start(self, task: str, event_view: str, run_id: str) -> None:
        self.i = 0

    def next(self) -> Reply | None:
        if self.i >= len(self.steps):
            return Reply([], stop="end_turn")
        s = self.steps[self.i]
        self.i += 1
        if s.get("kill"):
            from .trace import kill
            kill("scripted test")
            s = self.steps[self.i]
            self.i += 1
        if "say" in s:
            return Reply([], stop="end_turn", text=s["say"])
        return Reply([Call(f"s{self.i}", s["tool"], s.get("args", {}))], stop="tool_use",
                     text=s.get("text", ""), thinking=s.get("thinking", ""))

    def observe(self, results: list) -> None:
        self.seen += results


REPLAYS = Path(__file__).resolve().parent.parent / "examples" / "replays"


def _same_event(a: str, b: str) -> bool:
    mask = lambda t: re.sub(r"\b[0-9a-f]{7,40}\b", "#", t or "")  # commit hashes differ every time the demo is built
    return mask(a) == mask(b)


def replay_for(event: dict | None) -> "ScriptedBackend":
    """PROWL_REPLAY_TRACE, or the recording in examples/replays/ made for an event like this one."""
    if os.getenv("PROWL_REPLAY_TRACE"):
        return ScriptedBackend.from_trace(Path(os.environ["PROWL_REPLAY_TRACE"]))
    if event is None:
        raise NoRecording("Offline replay needs an event to look up its recording.")
    for path in sorted(REPLAYS.glob("*.jsonl")):
        first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
        ev = first.get("event", {}) if first.get("kind") == "run_start" else {}
        if ev.get("type") == event.get("type") and _same_event(ev.get("title", ""), event.get("title", "")):
            return ScriptedBackend.from_trace(path)
    raise NoRecording(f"No recording matches this {event.get('type')} event ({event.get('title', '')[:80]!r}).")


def make_backend(system_full: str, system_compact: str, tools: list, event: dict | None = None):
    """PROWL_BACKEND = auto | anthropic | treg | claude-code | replay.
    auto: Anthropic key, then Treg token, then a logged-in Claude Code on this machine.
    replay: no model at all; recorded decisions for the demo scenarios (examples/replays/), see replay_for()."""
    choice = os.getenv("PROWL_BACKEND", "auto").strip().lower()
    valid = ("auto", "anthropic", "treg", "claude-code", "replay", "none")
    if choice not in valid:
        raise BackendError(f"PROWL_BACKEND={choice!r} is not a backend; use one of {', '.join(valid[:5])}. "
                           "(Model names go in PROWL_CLAUDE_MODEL / PROWL_MODEL / PROWL_TREG_MODEL.)", fatal=True)
    if choice == "replay":
        return replay_for(event)
    if choice == "anthropic" or (choice == "auto" and os.getenv("ANTHROPIC_API_KEY")):
        return AnthropicBackend(os.getenv("PROWL_MODEL", "claude-opus-5-5"), os.getenv("PROWL_EFFORT", "high"),
                                system_full, tools)
    if choice == "treg" or (choice == "auto" and os.getenv("TREG_TOKEN")):
        if not os.getenv("TREG_TOKEN"):
            raise BackendError("PROWL_BACKEND=treg but TREG_TOKEN is not set", fatal=True)
        return TregBackend(os.environ["TREG_TOKEN"], os.getenv("PROWL_TREG_MODEL", "claude-opus-5"), system_compact,
                           max_call_cost=float(os.getenv("PROWL_TREG_MAX_CALL_USD", "0.50")))
    if choice in ("claude-code", "auto"):
        binary = find_claude()
        if binary:
            return ClaudeCodeBackend(binary, os.getenv("PROWL_CLAUDE_MODEL", "sonnet"), system_full + json_protocol(tools),
                                     max_call_cost=float(os.getenv("PROWL_CLAUDE_MAX_CALL_USD", "0.50")))
        if choice == "claude-code":
            raise BackendError("PROWL_BACKEND=claude-code but no `claude` binary found (set PROWL_CLAUDE_BIN)", fatal=True)
    raise BackendError("no model backend: set ANTHROPIC_API_KEY or TREG_TOKEN in .env, or install and log in to "
                       "Claude Code (see README)", fatal=True)

"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money = n => "$" + Number(n || 0).toFixed(2);
const hhmm = t => (t || "").slice(11, 16);

const TYPE = { ci_failure: "CI failure", pull_request: "Pull request", issue: "Issue" };
const OUTCOME = { fix_proposed: "Fix proposed", "report:review": "Review ready", "report:triage": "Triage posted",
  "report:diagnosis": "Diagnosis posted", escalated: "Needs you", killed: "Stopped", backend_error: "Model unavailable", running: "Working" };
const lampFor = s => s === "running" ? "live" : s === "escalated" ? "warn" : (s === "killed" || s === "backend_error") ? "stop" : "ok";
const DOCS = { "pull_request.md": "Pull request", "fix.patch": "The fix", "review.md": "Review", "triage.md": "Triage",
  "diagnosis.md": "Diagnosis", "escalation.md": "Note to a human", "verification_failed.md": "Verification failed",
  "fixup.md": "Cosmetic fixup (its own branch, never the author's)", "fixup.patch": "The fixup", "github.md": "GitHub" };

/* ---------- the line ---------- */
const H = 44;
const ST = {
  repo:   { x: 20,  y: 30,  w: 160, name: "Repo watch", about: "Runs your tests on every new commit and notices new branches. Nobody writes these events by hand." },
  inbox:  { x: 20,  y: 182, w: 160, name: "Inbox", about: "Issues and webhooks arrive here as files, like the form on this page writes." },
  queue:  { x: 240, y: 106, w: 130, name: "Queue", about: "Every event is saved to disk before it runs, so a crash or a stop never loses one." },
  agent:  { x: 420, y: 106, w: 130, name: "Agent", about: "The agent reads the evidence and picks one action at a time. It works in a throwaway copy of the repo." },
  tools:  { x: 600, y: 106, w: 130, name: "Tools", about: "Read, search, edit, run the tests. There is no shell and no network tool to misuse." },
  guard:  { x: 780, y: 106, w: 120, name: "Guard", about: "Code that checks every action: no editing tests, no secrets out, no fix without passing tests, never main." },
  fix:    { x: 935, y: 14,  w: 132, name: "Fix branch", about: "Committed to a prowl/ branch only after the tests pass on that exact code. Your checkout is untouched." },
  report: { x: 935, y: 106, w: 132, name: "Report", about: "A CI diagnosis, a pull-request review with line comments, or an issue triage, posted to the outbox (and to GitHub in GitHub mode)." },
  human:  { x: 935, y: 198, w: 132, name: "Needs you", about: "When it cannot be sure, or a budget runs out, it stops and writes down what it found." },
  verify: { x: 1095, y: 14, w: 125, name: "Re-test", about: "The fix branch is tested again in a clean checkout. If that fails, it is marked do-not-merge." },
};
const mid = k => [ST[k].x + ST[k].w / 2, ST[k].y + H / 2];
const R = k => ST[k].x + ST[k].w, L = k => ST[k].x, CY = k => ST[k].y + H / 2;
const TRACKS = {
  "repo-queue":   `M${R("repo")} ${CY("repo")} H210 V${CY("queue")} H${L("queue")}`,
  "inbox-queue":  `M${R("inbox")} ${CY("inbox")} H210 V${CY("queue")}`,
  "queue-agent":  `M${R("queue")} ${CY("queue")} H${L("agent")}`,
  "agent-tools":  `M${R("agent")} ${CY("agent")} H${L("tools")}`,
  "tools-guard":  `M${R("tools")} ${CY("tools")} H${L("guard")}`,
  "guard-fix":    `M${R("guard")} ${CY("guard")} H920 V${CY("fix")} H${L("fix")}`,
  "guard-report": `M${R("guard")} ${CY("guard")} H${L("report")}`,
  "guard-human":  `M${R("guard")} ${CY("guard")} H920 V${CY("human")} H${L("human")}`,
  "fix-verify":   `M${R("fix")} ${CY("fix")} H${L("verify")}`,
  "back":         `M${ST.guard.x + 60} ${ST.guard.y} V72 H${ST.agent.x + 65} V${ST.agent.y}`,
};

function drawLine() {
  const svg = $("line");
  let html = "";
  for (const [id, d] of Object.entries(TRACKS)) html += `<path class="trk${id === "back" ? " back" : ""}" id="trk-${id}" d="${d}"/>`;
  html += `<text class="trk-note" x="${ST.agent.x + 80}" y="66">each result goes back to the agent</text>`;
  for (const [k, s] of Object.entries(ST)) {
    html += `<g class="st" id="st-${k}" data-st="${k}" tabindex="0" role="button" aria-label="${esc(s.name)}">
      <rect x="${s.x}" y="${s.y}" width="${s.w}" height="${H}" rx="4"/>
      <circle cx="${s.x + 18}" cy="${s.y + H / 2}" r="7"/>
      <text class="name" x="${s.x + 33}" y="${s.y + 28}">${esc(s.name)}</text>
      <text class="count" id="cnt-${k}" x="${s.x + s.w - 10}" y="${s.y + 28}" text-anchor="end"></text></g>`;
  }
  html += `<g id="train" style="display:none"><circle r="8" cx="0" cy="0"/></g>`;
  svg.innerHTML = html;
  svg.querySelectorAll(".st").forEach(g => {
    g.addEventListener("click", () => pickStation(g.dataset.st));
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickStation(g.dataset.st); } });
  });
}

let picked = null;
function pickStation(k) {
  picked = picked === k ? null : k;
  document.querySelectorAll(".st").forEach(g => g.classList.toggle("picked", g.dataset.st === picked));
  renderStationInfo();
}
function stationCounts() {
  const date = new Date();
  const day = S.server_day || `${date.getFullYear()}${String(date.getMonth() + 1).padStart(2, "0")}${String(date.getDate()).padStart(2, "0")}`;
  const today = S.runs.filter(r => r.id.startsWith(day)), c = {};
  c.repo = today.filter(r => /^(sentinel|branch):/.test(r.source || "")).length;
  c.inbox = today.length - c.repo;
  c.queue = (S.pending || []).length;
  c.agent = today.reduce((a, r) => a + (r.step || 0), 0);
  c.tools = today.reduce((a, r) => a + (r.tools || 0), 0);
  c.guard = today.reduce((a, r) => a + (r.blocks || 0), 0);
  c.fix = today.filter(r => r.state === "fix_proposed").length;
  c.report = today.filter(r => (r.state || "").startsWith("report:")).length;
  c.human = today.filter(r => r.state === "escalated").length;
  c.verify = today.filter(r => r.verified === true).length;
  return c;
}
const COUNT_WORDS = { repo: n => `${n} event${n === 1 ? "" : "s"} found today`, inbox: n => `${n} event${n === 1 ? "" : "s"} today`,
  queue: n => n ? `${n} waiting now` : "nothing waiting", agent: n => `${n} decisions today`, tools: n => `${n} actions today`,
  guard: n => `${n} action${n === 1 ? "" : "s"} blocked today`, fix: n => `${n} fix${n === 1 ? "" : "es"} today`,
  report: n => `${n} report${n === 1 ? "" : "s"} today`, human: n => `${n} handed over today`, verify: n => `${n} passed today` };
function renderStationInfo() {
  const box = $("station-info");
  if (!picked) { box.innerHTML = "<p>Select a station to see what happens there.</p>"; return; }
  const s = ST[picked], n = stationCounts()[picked];
  box.innerHTML = `<h3>${esc(s.name)}</h3><p>${esc(s.about)} <strong>${esc(COUNT_WORDS[picked](n))}.</strong></p>`;
}

/* where the selected run has been, from its trace */
function journey(sum, recs) {
  const st = {}, lit = new Set();
  const src = /^(sentinel|branch):/.test(sum.source || "") ? "repo" : "inbox";
  st[src] = "ok"; st.queue = "ok"; lit.add(src + "-queue");
  const has = k => recs.some(r => r.kind === k);
  if (has("model") || has("run_start")) { st.agent = "ok"; lit.add("queue-agent"); }
  if (has("tool_call")) { st.tools = "ok"; st.guard = "ok"; lit.add("agent-tools"); lit.add("tools-guard"); lit.add("back"); }
  const lastGuard = [...recs].reverse().find(r => r.kind === "guard_block" || r.kind === "tool_result");
  if (lastGuard && lastGuard.kind === "guard_block") st.guard = "stop";
  const out = sum.state;
  if (out === "fix_proposed") { st.fix = "ok"; lit.add("guard-fix"); }
  else if (out.startsWith("report:")) { st.report = "ok"; lit.add("guard-report"); }
  else if (out === "escalated") { st.human = "stop"; lit.add("guard-human"); }
  if (sum.verified === true) { st.verify = "ok"; lit.add("fix-verify"); }
  if (sum.verified === false) { st.verify = "stop"; lit.add("fix-verify"); }
  let here = { fix_proposed: sum.verified === null ? "fix" : "verify", escalated: "human" }[out] || (out.startsWith("report:") ? "report" : null);
  if (out === "running" || out === "killed" || out === "backend_error") {
    // where the run was last active: the most recent decision, action or block in its trace
    const last = [...recs].reverse().find(r => ["model", "tool_call", "tool_result", "guard_block", "cancelled"].includes(r.kind));
    const k = last && last.kind;
    here = k === "guard_block" ? "guard" : (k === "tool_call" || k === "tool_result" || k === "cancelled") ? "tools" : "agent";
    st[here] = out === "running" ? "live" : "stop";
  }
  return { st, lit, here };
}
function paintLine(sum, recs) {
  if (!document.querySelector(".workflow-map").open) return;
  if (!$("train")) drawLine();
  const j = sum ? journey(sum, recs) : { st: {}, lit: new Set(), here: null };
  for (const k of Object.keys(ST)) $("st-" + k).setAttribute("class", "st " + (j.st[k] || "") + (k === picked ? " picked" : ""));
  for (const id of Object.keys(TRACKS)) $("trk-" + id).classList.toggle("lit", j.lit.has(id));
  const train = $("train");
  if (j.here) {
    const [x] = mid(j.here), first = train.style.display === "none";
    if (first) train.style.transition = "none";  // appear in place; only moves between stations animate
    train.setAttribute("transform", `translate(${x} ${ST[j.here].y - 2})`);
    train.style.display = "";
    if (first) { train.getBoundingClientRect(); train.style.transition = ""; }
  } else train.style.display = "none";
  const c = stationCounts();
  for (const k of Object.keys(ST)) $("cnt-" + k).textContent = c[k] || "";
}

/* ---------- state ---------- */
let S = { runs: [], pending: [] }, selected = null, pinned = false, detail = null, tab = "steps";
let onlyProblems = false, showAll = false, filter = "all", connected = false, tabPinned = false;
const publishRequests = new Set(), publishMessages = new Map();
const needsAttention = r => (S.publishing && r.delivery === "staged") ||
  ["unknown", "blocked"].includes(r.delivery) || ["escalated", "backend_error", "error"].includes(r.state);
const runLabel = r => ({staged: S.publishing ? "Awaiting approval" : "Dry run", sending: "Publishing",
  published: "Published", unknown: "Delivery unconfirmed", blocked: "Publication blocked"})[r.delivery] ||
  OUTCOME[r.state] || r.state || "Unknown";
const open = new Set();

function renderTop() {
  const w = S.watcher || {};
  let lamp = "", text;
  if (S.killed) { lamp = "stop"; text = S.paused ? "Paused by the kill switch" : "Stopped by the kill switch"; }
  else if (w.alive) { lamp = "ok"; text = `On duty, watching <code>${esc((w.repos || []).join(", ") || "the inbox")}</code>`; }
  else text = "Off duty. Start it with <code>python -m prowl watch</code> (or <code>--offline</code>)";
  $("duty-lamp").className = "lamp " + lamp;
  $("duty-text").innerHTML = text;
  $("publish-mode").textContent = !S.publishing ? "Dry run" : S.approval_required ? "Approval mode" : "Auto-publish";
  const stop = $("stop");
  stop.disabled = !!S.killed; stop.textContent = S.killed ? "Stopped" : "Stop everything";
  const b = $("banner");
  b.hidden = !S.killed;
  if (S.killed) {
    const key = `${S.stop_reason || ""}:${!!S.paused}`;
    if (b.dataset.key !== key) {
      b.dataset.key = key;
      b.innerHTML = `<span>Everything stopped (${esc(S.stop_reason || "manual")}). Work in progress was cancelled, not finished.</span>`
        + `<button type="button" class="resume" id="resume">Resume watching</button>`;
    }
  } else {
    b.dataset.key = "";
  }
}

function renderRepoSelect() {
  const sel = $("i-repo");
  const repos = S.allowed_repos || [];
  const key = repos.join("\n");
  if (sel.dataset.key === key) return;
  const prev = sel.value;
  sel.dataset.key = key;
  sel.innerHTML = repos.length
    ? repos.map(r => `<option value="${esc(r)}">${esc(r)}</option>`).join("")
    : `<option value="">No watched repo</option>`;
  if (repos.includes(prev)) sel.value = prev;
  sel.disabled = !repos.length;
}

function renderRuns() {
  const focused = $("runs").contains(document.activeElement) && document.activeElement.dataset.id;
  renderRepoSelect();
  const list = $("runs");
  const attention = S.runs.filter(needsAttention);
  $("attention-count").textContent = attention.length;
  const query = $("run-search").value.trim().toLowerCase();
  const pool = (filter === "attention" ? attention : S.runs)
    .filter(r => !query || `${r.title} ${r.repo || ""} ${runLabel(r)}`.toLowerCase().includes(query));
  const shown = showAll ? pool : pool.slice(0, 10);
  if (!pool.length) list.innerHTML = `<li class="empty">${query ? "No matching runs." : filter === "attention" ? "You’re caught up." : "No runs yet."}</li>`;
  else list.innerHTML = shown.map(r => `<li><button type="button" data-id="${esc(r.id)}" aria-current="${r.id === selected}">
      <span class="lamp ${needsAttention(r) ? "warn" : lampFor(r.state)}" aria-hidden="true"></span><span class="t">${esc(r.title)}</span>
      <span class="m"><span>${esc(runLabel(r))}</span><span>${esc(TYPE[r.type] || r.type || "")}</span>
      <span>${esc(hhmm(r.started))}</span></span></button></li>`).join("")
    + (pool.length > 10 ? `<li><button class="show-all" type="button" id="show-all">${showAll ? "Show the latest 10" : `Show all ${pool.length} runs`}</button></li>` : "");
  if (focused) $("runs").querySelector(`button[data-id="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  const p = S.pending || [];
  $("queue").textContent = p.length ? `${p.length} in queue: ${p.map(e => (e.active ? "[running] " : "") + e.title).join("; ")}` : "";
  const feed = (S.sentinel || []).slice().reverse();
  $("feed").innerHTML = feed.length ? feed.map(r => `<li><time>${esc((r.t || "").slice(11, 19))}</time><span>${esc(feedText(r))}</span></li>`).join("")
    : `<li class="empty">Nothing yet. The watcher checks the repo every few seconds.</li>`;
}
function feedText(r) {
  switch (r.kind) {
    case "base_tested": return `Ran the tests at ${r.commit}: ${r.exit_code === 0 ? "passing" : "failing"}`;
    case "base_untested": return `Skipped ${r.repo || "repo"} check: ${r.reason || "untested"}`;
    case "ci_failure_detected": return "Tests fail, so a CI-failure run was queued";
    case "flaky_detected": return `Flaky: ${r.signature} failed, then passed on a re-run of ${r.commit}. Not a code bug, so nothing was changed`;
    case "branch_detected": return `New branch ${r.branch}, so a review was queued`;
    case "duplicate_skipped": return `Same failure already has a fix open (${r.open_fix}), skipped`;
    case "github_synced": return `Synced GitHub ${r.slug || ""}: ${(r.open_prs || []).length} PR(s), ${r.new_issues || 0} new issue(s)`;
    case "github_error": return `GitHub error (${r.slug || ""}): ${r.error || "unknown"}`;
    case "actions_detected": return `Failed GitHub Actions run queued (${r.run_id || ""})`;
    case "sentinel_error": return `Sentinel git error (${r.repo || ""}): ${r.error || "unknown"}`;
    default: return r.kind.replace(/_/g, " ");
  }
}

/* ---------- selected run ---------- */
function actionText(c) {
  const i = c.input || {};
  switch (c.tool) {
    case "read_event": return i.offset ? `Read more of the event` : "Read the event";
    case "review_changes": return i.section === "guidelines" ? "Read the review guidelines" : "Listed changed files";
    case "read_diff": return i.path ? `Read diff for ${i.path}` : "Read PR diff";
    case "compare_tests": return "Compared PR head and base tests";
    case "who_uses": return `Checked callers of ${i.symbol}`;
    case "list_files": return `Listed files in ${i.path || "."}`;
    case "read_file": return `Read ${i.path}` + (i.start_line ? ` lines ${i.start_line}–${i.end_line || "end"}` : "");
    case "search": return `Searched for ${i.pattern}`;
    case "edit_file": return `Edited ${i.path}`;
    case "run_tests": return "Ran the tests";
    case "propose_fix": return `Proposed a fix: ${i.title}`;
    case "push_fixup": return `Pushed a cosmetic fixup: ${i.title}`;
    case "post_report": return `Posted a ${i.kind}: ${i.title}` + (i.findings && i.findings.length ? ` (${i.findings.length} line comment${i.findings.length > 1 ? "s" : ""})` : "");
    case "escalate": return `Handed to a human: ${i.reason}`;
    default: return c.tool;
  }
}
function resultText(tool, out) {
  if (tool === "run_tests") {
    if (/^cancelled/i.test(out)) return "cancelled";
    if (/^tests timed out/i.test(out)) return "timed out";
    if (/^sandbox unavailable/i.test(out)) return "sandbox unavailable";
    const m = out.match(/\d+ (?:failed|passed|error)[^\n<]*/);
    return (out.includes("PASSED") ? "passed" : "failed") + (m ? `, ${m[0].trim()}` : "");
  }
  const first = out.replace(/<\/?untrusted[^>]*>/g, "").trim().split("\n")[0];
  return first.length > 90 ? first.slice(0, 90) + "…" : first;
}
function reasoning(r) {
  if (r.thinking) return r.thinking;
  const m = (r.text || "").match(/"notes"\s*:\s*"((?:[^"\\]|\\.)*)"/);
  if (m) { try { return JSON.parse(`"${m[1]}"`); } catch { return m[1]; } }
  return r.text || "";
}
function diffHtml(text) {
  return text.split("\n").map(l => `<span class="${l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}">${esc(l)}</span>`).join("\n");
}
function md(src) {
  const inline = s => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|\s)_([^_\s][^_]*?)_(?=\s|$|[.,;:])/g, "$1<em>$2</em>");
  let html = "", code = null, lang = "", list = false;
  const close = () => { if (list) { html += "</ul>"; list = false; } };
  for (const l of src.split("\n")) {
    if (l.startsWith("```")) {
      if (code) { html += `<pre class="${lang === "diff" ? "diff" : ""}">${lang === "diff" ? diffHtml(code.join("\n")) : esc(code.join("\n"))}</pre>`; code = null; }
      else { close(); code = []; lang = l.slice(3).trim(); }
      continue;
    }
    if (code) { code.push(l); continue; }
    const h = l.match(/^(#{1,3})\s+(.*)/);
    if (h) { close(); html += `<h${h[1].length + 2}>${inline(h[2])}</h${h[1].length + 2}>`; continue; }
    const li = l.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (li) { if (!list) { html += "<ul>"; list = true; } html += `<li>${inline(li[1])}</li>`; continue; }
    if (!l.trim()) { close(); continue; }
    close(); html += `<p>${inline(l)}</p>`;
  }
  close();
  if (code) html += `<pre>${esc(code.join("\n"))}</pre>`;
  return html;
}

function stepsHtml(recs) {
  const groups = new Map();
  for (const r of recs) { if (!groups.has(r.step)) groups.set(r.step, []); groups.get(r.step).push(r); }
  let html = "";
  for (const [n, rs] of groups) {
    const problem = rs.some(r => ["guard_block", "tool_error", "cancelled", "killed", "backend_error", "no_outcome", "budget_stop"].includes(r.kind));
    if (onlyProblems && !problem) continue;
    let body = "";
    for (const [i, r] of rs.entries()) {
      const key = `${detail.summary.id}:${n}:${i}`;
      if (r.kind === "run_start") {
        const e = r.event || {};
        const kind = { ci_failure: "a CI failure", pull_request: "a pull request", issue: "an issue" }[e.type] || "an event";
        body += `<p class="note">Picked up ${esc(kind)} from ${/^(sentinel|branch):/.test(e.source || "") ? "repo watch" : "the inbox"}, using ${esc(r.backend)} (${esc(r.model)}). Budget: ${esc(r.max_steps)} steps, ${money(r.max_cost_usd)}.</p>`;
      } else if (r.kind === "model") {
        const why = reasoning(r);
        if (why) body += `<p class="why clamp" id="why-${esc(key)}">${esc(why)}</p>` + (why.length > 260 ? `<button class="more" type="button" data-why="why-${esc(key)}">Show all</button>` : "");
      } else if (r.kind === "tool_call") {
        const res = rs.slice(i + 1).find(x => x.tool === r.tool && (x.kind === "tool_result" || x.kind === "guard_block" || x.kind === "tool_error"));
        const lamp = !res ? "live" : res.kind === "tool_result" ? "ok" : "stop";
        body += `<div class="act"><span class="lamp ${lamp}" aria-hidden="true"></span>${esc(actionText(r))}` +
          (res && res.kind === "tool_result" ? ` <span class="res">${esc(resultText(r.tool, res.output || ""))}</span>` : "") + `</div>`;
        if (r.tool === "edit_file") body += `<pre class="diff">${diffHtml((r.input.old_text || "").split("\n").map(l => "-" + l).join("\n") + "\n" + (r.input.new_text || "").split("\n").map(l => "+" + l).join("\n"))}</pre>`;
        if (res && res.kind === "tool_result" && ["run_tests", "read_file", "search", "read_event", "list_files", "review_changes", "read_diff", "compare_tests", "who_uses"].includes(r.tool))
          body += `<details data-key="${esc(key)}"${open.has(key) ? " open" : ""}><summary>Show output</summary><pre>${esc(res.output)}</pre></details>`;
      } else if (r.kind === "guard_block") {
        body += `<p class="blocked"><strong>Blocked by the guard.</strong> ${esc(r.reason)}</p>`;
      } else if (r.kind === "tool_error") {
        body += `<p class="blocked"><strong>Action failed.</strong> ${esc(r.error)}</p>`;
      } else if (r.kind === "cancelled") {
        body += r.reason
          ? `<p class="blocked"><strong>Cancelled by the kill switch</strong> while it ran, before anything was written: ${esc(actionText(r))}</p>`
          : `<p class="blocked"><strong>Cancelled by the kill switch</strong> before it ran: ${esc(actionText(r))}</p>`;
      } else if (r.kind === "skipped") {
        body += `<p class="note">Skipped ${esc(r.tool)}: the run already had its outcome.</p>`;
      } else if (r.kind === "killed") {
        body += `<p class="note bad">Stopped by the kill switch (${esc(r.reason)})${r.stopped_after_ms != null ? `, ${esc(r.stopped_after_ms)} ms after it was pressed` : ""}.</p>`;
      } else if (r.kind === "budget_stop" || r.kind === "no_outcome") {
        body += `<p class="note bad">Stopped without a result (${esc(r.reason)}), so it was handed to a human.</p>`;
      } else if (r.kind === "backend_error") {
        body += `<p class="note bad">The model was unavailable: ${esc(r.error)}</p>`;
      } else if (r.kind === "run_end") {
        body += `<p class="note ${lampFor(r.outcome) === "ok" ? "good" : ""}">Finished: ${esc(OUTCOME[r.outcome] || r.outcome)}${r.branch ? ` on branch <code>${esc(r.branch)}</code>` : ""}. ${esc(r.steps)} steps, ${money(r.total_cost_usd)}.</p>`;
      } else if (r.kind === "independent_verification") {
        body += `<p class="note ${r.passed === true ? "good" : r.passed === false ? "bad" : ""}">${esc(verificationLabel(r, detail.summary.type === "pull_request"))}</p>`;
      }
    }
    if (body) html += `<li><div class="n">${n || ""}</div><div>${body}</div></li>`;
  }
  return html ? `<ol class="steps">${html}</ol>` : `<p class="empty">${onlyProblems ? "No problems in this run." : "Waiting for the first step…"}</p>`;
}

function resultHtml() {
  const s = detail.summary, files = detail.outbox || {};
  let html = "";
  const verification = detail.records.find(r => r.kind === "independent_verification");
  if (verification)
    html += `<div class="verify"><span class="lamp ${verification.passed ? "ok" : "stop"}" aria-hidden="true"></span>${esc(verificationLabel(verification, s.type === "pull_request"))}</div>`;
  // the pull request already contains the diff, so the raw patch is only shown on its own
  const names = Object.keys(files).filter(n => n !== "github.md").filter(n => !(n === "fix.patch" && files["pull_request.md"]) && !(n === "fixup.patch" && files["fixup.md"]));
  for (const name of names) {
    const file = files[name];
    const firstLine = file.split("\n", 1)[0];
    const text = firstLine.replace(/^#\s+/, "").trim() === s.title && firstLine.startsWith("#")
      ? file.slice(firstLine.length).trimStart() : file;
    const body = name.endsWith(".patch") ? `<pre class="diff">${diffHtml(file)}</pre>` : `<div class="md">${md(text)}</div>`;
    html += `<article class="doc"><h3>${esc(DOCS[name] || name)}</h3>${body}</article>`;
  }
  return html || `<p class="empty">${s.state === "running" ? "No result yet. It appears here when the run posts it." : "This run left no result in the outbox."}</p>`;
}

function chainHtml(c, id) {
  if (!c) return "";
  const text = c.status === "intact"
    ? (c.signed
      ? `Hash chain intact & HMAC-signed: all ${c.records} records are unaltered and verified.`
      : `Hash chain intact (legacy unsigned): all ${c.records} records are in order.`)
    : c.status === "broken" ? `Hash chain broken or signature mismatch at record ${c.bad_line}: a line was edited, removed, reordered, or forged.`
    : c.status === "unchained" ? "This trail was written before hash-chaining, so it cannot be checked."
    : c.status === "unverified" ? `Hash chain intact: all ${c.records} records are in order. Its signatures were made on another machine, so they can only be checked with that machine's key.` : "";
  return text ? `<p class="note ${c.status === "intact" ? "good" : c.status === "broken" ? "bad" : ""}">${esc(text)} Check it yourself: <code>python -m prowl audit ${esc(id)}</code></p>` : "";
}

function renderPublication() {
  const actions = detail?.github_actions || [];
  $("publish-card").hidden = !actions.length;
  if (!actions.length) return;
  const id = detail.summary.id;
  const pending = publishRequests.has(id);
  const runUrl = githubUrl(detail.records.find(r => r.kind === "run_start")?.event?.github?.url);
  const target = $("publish-target");
  target.hidden = !runUrl;
  if (runUrl) target.href = runUrl;
  else target.removeAttribute("href");
  const delivery = detail.delivery;
  const staged = delivery === "staged";
  const trusted = detail.chain?.status === "intact" && detail.chain.signed;
  const enabled = detail.publishing && S.publishing;
  const button = $("approve-publish");
  button.hidden = !staged || !enabled;
  button.disabled = pending || !connected || !trusted || !!S.killed;
  button.textContent = pending ? "Publishing…" : "Approve & publish";
  const labels = {done: "Published", "dry-run": "Staged", sending: "Sending"};
  const markup = `<ul class="publication-list">${actions.map(action => {
    const status = labels[action.status] || (action.status ? action.status.split(":", 1)[0] : "Queued");
    const url = githubUrl(action.url);
    const link = url
      ? `<a href="${esc(url)}" target="_blank" rel="noopener">Open on GitHub ↗</a>` : "";
    const reason = action.note || (status !== labels[action.status] ? action.status?.split(": ").slice(1).join(": ") : "");
    const kind = action.path?.endsWith("/reviews") ? "Post the pull request review" :
      action.path?.endsWith("/pulls") ? "Open a draft pull request" : action.do === "push" ? "Push the agent’s branch" : action.what;
    const branch = action.do === "push" ? action.branch : action.path?.endsWith("/pulls") ? action.payload?.base : "";
    return `<li><span class="publish-status" data-status="${esc(status)}">${esc(status)}</span>
      <div><strong>${esc(kind || "")}</strong>${branch ? ` <code>${esc(branch)}</code>` : ""}${reason ? `<p>${esc(reason)}</p>` : ""}${link}</div></li>`;
  }).join("")}</ul>`;
  const list = $("publish-actions");
  if (list.rendered !== markup) { list.innerHTML = markup; list.rendered = markup; }
  const message = publishMessages.get(id);
  const guidance = {
    sending: "A write is in progress. Check GitHub if it remains in this state.",
    unknown: "GitHub delivery is unconfirmed. Check the remote result before retrying.",
    blocked: "Publication stopped. See the affected action above.",
    published: "GitHub confirmed all actions."
  };
  const text = pending ? "Waiting for GitHub…" : message || (staged && !enabled ? "Dry run. Start the watcher with --publish --approve to publish from here."
    : staged && !trusted ? "Approval requires a valid trace signed by this installation."
    : staged && S.killed ? "Resume watching before approving." : guidance[delivery] || "");
  if ($("approve-msg").textContent !== text) $("approve-msg").textContent = text;
}

function renderRun() {
  const has = !!detail;
  $("run-empty").hidden = has; $("run-body").hidden = !has;
  paintLine(has ? detail.summary : null, has ? detail.records : []);
  if (!has) return;
  const s = detail.summary;
  if (!tabPinned) tab = s.state === "running" ? "steps" : "result";
  const event = detail.records.find(r => r.kind === "run_start")?.event;
  renderPublication();
  $("run-title").textContent = s.title;
  const overview = $("review-overview");
  const markup = reviewOverviewHtml(detail);
  if (overview.rendered !== markup) { overview.innerHTML = markup; overview.rendered = markup; }
  $("run-meta").innerHTML = `<span class="state"><span class="lamp ${lampFor(s.state)}" aria-hidden="true"></span>${esc(OUTCOME[s.state] || s.state)}</span>
    <span>${esc(TYPE[s.type] || s.type || "")}</span><span>${esc(event?.github?.slug || s.repo || "")}</span><span>Started ${esc(hhmm(s.started))}</span>
    <span>${esc(s.backend || "")} ${s.model ? "(" + esc(s.model) + ")" : ""}</span>`
    + (s.backend === "replay" ? `<span class="pill">Replay (recorded decisions)</span>` : "");
  const sp = Math.min(100, 100 * (s.step || 0) / (s.max_steps || 30)), cp = Math.min(100, 100 * (s.cost_usd || 0) / (s.max_cost || 1));
  $("gauges").innerHTML = `<div class="gauge${sp > 75 ? " hot" : ""}" role="img" aria-label="${esc(s.step)} of ${esc(s.max_steps)} steps used">Steps ${esc(s.step)} of ${esc(s.max_steps)}<div class="bar-o"><div class="bar-i" style="width:${sp}%"></div></div></div>
    <div class="gauge${cp > 75 ? " hot" : ""}" role="img" aria-label="${money(s.cost_usd)} of ${money(s.max_cost)} spent">Spent ${money(s.cost_usd)} of ${money(s.max_cost)}<div class="bar-o"><div class="bar-i" style="width:${cp}%"></div></div></div>`;
  for (const b of document.querySelectorAll(".tabs button")) {
    b.setAttribute("aria-selected", b.dataset.tab === tab);
    b.tabIndex = b.dataset.tab === tab ? 0 : -1;
  }
  $("panel").setAttribute("aria-labelledby", `tab-${tab}`);
  const panel = $("panel");
  if (tab === "steps") panel.innerHTML = `<label class="filter"><input type="checkbox" id="only"${onlyProblems ? " checked" : ""}> Show only blocks, errors and stops</label>` + stepsHtml(detail.records);
  else if (tab === "result") panel.innerHTML = resultHtml();
  else panel.innerHTML = `<p class="note">Every line the agent logged, in order. In a terminal: <code>python -m prowl replay ${esc(s.id)}</code></p>${chainHtml(detail.chain, s.id)}<pre>${esc(detail.records.map(r => JSON.stringify(r)).join("\n"))}</pre>`;
}

/* ---------- data ---------- */
const CSRF = document.querySelector('meta[name="prowl-token"]')?.content || "";
async function getJSON(url, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if ((opts.method || "GET").toUpperCase() === "POST" && CSRF) headers["X-Prowl-Token"] = CSRF;
  const r = await fetch(url, { ...opts, headers });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r.json();
}


const initialEmpty = $("run-empty").innerHTML;
const loadSelected = runLoader(
  (id, signal) => getJSON("/api/run?id=" + encodeURIComponent(id), { signal }),
  data => { detail = data; $("run-empty").innerHTML = initialEmpty; renderRun(); },
  () => {
    detail = null; renderRun();
    $("run-empty").innerHTML = 'Could not load this run. <button type="button" id="retry-run">Retry</button>';
  }
);
function showSelected(force = false) {
  if (detail && detail.summary.id !== selected) {
    detail = null; renderRun();
    $("run-empty").textContent = "Loading selected run…";
  }
  return loadSelected(S.runs.find(r => r.id === selected), force);
}
$("run-empty").addEventListener("click", e => { if (e.target.id === "retry-run") showSelected(true); });
let lastState;
const tick = watchState(async () => {
  try { S = await getJSON("/api/state"); }
  catch {
    lastState = null;
    connected = false;
    renderPublication();
    $("duty-text").textContent = "Connection lost. Reload or reconnect to try again.";
    $("duty-lamp").className = "lamp stop";
    return;
  }
  connected = true;
  if (!pinned || !S.runs.some(r => r.id === selected)) {
    const next = (S.runs.find(needsAttention) || S.runs.find(r => r.state === "running") || S.runs[0] || {}).id || null;
    if (next !== selected) {  selected = next; }
  }
  const { now, ...visible } = S;
  const key = JSON.stringify([visible, selected]);
  if (lastState !== key) {
    renderTop();
    renderRuns();
    renderPublication();
    if (detail) paintLine(detail.summary, detail.records);
    if (picked) renderStationInfo();
    lastState = key;
  }
   await showSelected();
}, true);

/* ---------- events ---------- */
$("run-search").addEventListener("input", () => { showAll = false; renderRuns(); });
document.querySelector(".run-filters").addEventListener("click", e => {
  const button = e.target.closest("button[data-filter]");
  if (!button) return;
  filter = button.dataset.filter;
  showAll = false;
  document.querySelectorAll(".run-filters button").forEach(b => b.setAttribute("aria-pressed", b === button));
  renderRuns();
});
$("runs").addEventListener("click", e => {
  if (e.target.id === "show-all") { showAll = !showAll; renderRuns(); return; }
  const b = e.target.closest("button[data-id]"); if (!b) return;
  selected = b.dataset.id; pinned = true;
  if (!tabPinned) tab = S.runs.find(r => r.id === selected)?.state === "running" ? "steps" : "result";
  syncHash(); renderRuns(); showSelected();
});
document.querySelector(".tabs").addEventListener("click", e => {
  const b = e.target.closest("button[data-tab]"); if (!b) return; tabPinned = true; tab = b.dataset.tab; syncHash(); renderRun();
});
// a run can be linked to: #run=<id>&tab=result
function syncHash() { history.replaceState(null, "", selected ? `#run=${encodeURIComponent(selected)}&tab=${tab}` : "#"); }
{
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("run")) { selected = h.get("run"); pinned = true; }
  if (["steps", "result", "raw"].includes(h.get("tab"))) { tabPinned = true; tab = h.get("tab"); }
}
document.querySelector(".tabs").addEventListener("keydown", e => {
  if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  const tabs = [...document.querySelectorAll(".tabs button")], i = tabs.findIndex(t => t.dataset.tab === tab);
  const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  tabPinned = true; tab = next.dataset.tab; syncHash(); renderRun(); next.focus();
});
$("panel").addEventListener("change", e => { if (e.target.id === "only") { onlyProblems = e.target.checked; renderRun(); } });
$("panel").addEventListener("click", e => {
  const m = e.target.closest("button.more");
  if (m) { const p = $(m.dataset.why); const clamped = p.classList.toggle("clamp"); m.textContent = clamped ? "Show all" : "Show less"; }
});
$("approve-publish").addEventListener("click", async () => {
  const id = detail?.summary.id;
  const button = $("approve-publish");
  if (!id || publishRequests.has(id) || button.disabled) return;
  const restoreFocus = document.activeElement === button;
  publishRequests.add(id);
  publishMessages.delete(id);
  pinned = true;
  renderPublication();
  try {
    const result = await getJSON("/api/approve", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: id }) });
    if (detail?.summary.id === id) {
      detail = { ...detail, github_actions: result.actions, delivery: result.delivery };
    }
  } catch (err) {
    publishMessages.set(id, err.message);
    if (detail?.summary.id === id) await showSelected(true);
  } finally {
    publishRequests.delete(id);
    renderPublication();
    if (detail?.summary.id === id && restoreFocus &&
        (document.activeElement === document.body || document.activeElement === button)) {
      (button.hidden || button.disabled ? $("approve-msg") : button).focus({ preventScroll: true });
    }
    void tick();
  }
});
$("panel").addEventListener("toggle", e => { const k = e.target.dataset && e.target.dataset.key; if (k) e.target.open ? open.add(k) : open.delete(k); }, true);
$("stop").addEventListener("click", async () => {
  $("stop").disabled = true;
  $("action-error").hidden = true;
  try { await getJSON("/api/kill", { method: "POST" }); } catch (err) { $("action-error").hidden = false; $("action-error").textContent = "Could not stop: " + err.message; $("stop").disabled = false; }
  tick();
});
$("banner").addEventListener("click", async e => {
  const btn = e.target.closest("#resume");
  if (!btn) return;
  btn.disabled = true;
  $("action-error").hidden = true;
  try { await getJSON("/api/resume", { method: "POST" }); } catch (err) { $("action-error").hidden = false; $("action-error").textContent = "Could not resume: " + err.message;  btn.disabled = false; }
  tick();
});
$("handover").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, msg = $("form-msg");
  const submit = f.querySelector("button[type=submit]");
  if (submit.disabled) return;
  submit.disabled = true;
  msg.className = "form-msg"; msg.textContent = "Handing over…";
  try {
    const r = await getJSON("/api/issue", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo: f.repo.value, title: f.title.value, body: f.body.value }) });
    msg.textContent = r.watcher ? `Issue handed over. prOwl picks it up within a few seconds.` : `Issue saved to the inbox. Start the watcher to process it.`;
    f.title.value = ""; f.body.value = ""; pinned = false; tick();
  } catch (err) { msg.className = "form-msg err"; msg.textContent = err.message; }
  finally { submit.disabled = false; }
});

document.querySelector(".workflow-map").addEventListener("toggle", () => paintLine(detail?.summary, detail?.records || []));
tick();

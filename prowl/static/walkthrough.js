"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money = n => "$" + Number(n || 0).toFixed(2);
const hhmm = t => (t || "").slice(11, 16);
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const secs = (a, b) => a && b ? Math.max(0, (new Date(b) - new Date(a)) / 1000) : 0;
const dur = s => s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
const strip = s => String(s || "").replace(/<\/?untrusted[^>]*>\n?/g, "").trim();
const testName = id => String(id || "").split("::").pop();

const TYPE = { ci_failure: "CI failure", pull_request: "Pull request", issue: "Issue" };
const OUTCOME = { fix_proposed: "Fix proposed", "report:review": "Review posted", "report:triage": "Triage posted",
  "report:diagnosis": "Diagnosis posted", escalated: "Needs a person", killed: "Stopped", backend_error: "Model unavailable", running: "Working" };
const lampFor = s => s === "running" ? "live" : s === "escalated" ? "warn" : (s === "killed" || s === "backend_error") ? "stop" : "ok";
const SANDBOX = { docker: "a Docker container with no network", netns: "a Linux namespace with no network", host: "a host process" };
const DOCS = { "pull_request.md": "The fix, as a pull request", "review.md": "The review", "triage.md": "The triage",
  "diagnosis.md": "The diagnosis", "escalation.md": "Note to a person", "verification_failed.md": "Verification failed",
  "fixup.md": "The cosmetic fixup (on its own branch)", "github.md": "GitHub plan" };

/* ---------- stages ---------- */
const STAGES = ["trigger", "test", "investigate", "change", "verify", "deliver"];
const NAME = { trigger: "Trigger", test: "Reproduce", investigate: "Investigate", change: "Change", verify: "Verify", deliver: "Deliver" };
const NAME_PR = { ...NAME, test: "Test PR and base", change: "Fixup" };
const ABOUT = {
  trigger: "What started this run. Nobody typed a command: repo watch found it, or it arrived in the inbox.",
  test: "Before touching anything, prOwl runs the tests itself, in a sandbox with no network, so it sees the failure with its own eyes.",
  investigate: "It reads the code, searches it, and checks what else depends on a function before it changes anything.",
  change: "It edits a throwaway copy of the repo. Your checkout, the tests and the test config are off limits.",
  verify: "It runs the tests on the changed code. After the run, the branch is tested again in a clean checkout.",
  deliver: "Every run ends in exactly one outcome: a fix branch, a review, a triage, or a note for a person.",
};
const ABOUT_PR = { ...ABOUT,
  test: "It runs the tests on the pull request and on the code it branches from, so it can tell a new failure from one that was already there.",
  change: "Only behaviour-identical cleanups such as typos and whitespace, on prOwl's own branch. The author's branch is never touched." };
const STATE_WORD = { done: "done", live: "working now", warn: "needs a person", stop: "stopped", skip: "not needed", off: "not reached" };
const STATE_LAMP = { done: "ok", live: "live", warn: "warn", stop: "stop" };
const LOOK = new Set(["read_event", "list_files", "read_file", "search", "read_diff", "review_changes", "who_uses"]);
const TESTS = new Set(["run_tests", "compare_tests"]);
const OUTS = new Set(["propose_fix", "push_fixup", "post_report", "escalate"]);
const RESULT_KINDS = ["tool_result", "guard_block", "tool_error", "cancelled"];

function reasoning(r) {
  if (r.thinking) return r.thinking;
  const m = (r.text || "").match(/"notes"\s*:\s*"((?:[^"\\]|\\.)*)"/);
  if (m) { try { return JSON.parse(`"${m[1]}"`); } catch { return m[1]; } }
  return (r.text || "").trim().startsWith("{") ? "" : (r.text || "");
}

function build(recs) {
  const st = Object.fromEntries(STAGES.map(k => [k, { k, items: [], n: 0, t0: null, t1: null }]));
  const start = recs.find(r => r.kind === "run_start") || {};
  // Index results once. Each call consumes the nearest later result for its tool.
  const pending = new Map(), used = new Set();
  for (let i = recs.length - 1; i >= 0; i--) {
    const r = recs[i];
    if (RESULT_KINDS.includes(r.kind)) {
      if (!pending.has(r.tool)) pending.set(r.tool, []);
      pending.get(r.tool).push(i);
    }
  }
  let edited = false, current = "trigger", why = [], killedAt = null, evidence = null;
  const put = (k, item, r, move = true) => {
    const s = st[k]; s.items.push(item); s.n++;
    if (r.t) { s.t0 = s.t0 || r.t; s.t1 = r.t; }
    if (move) current = k;
  };
  const stageOf = tool => TESTS.has(tool) ? (edited ? "verify" : "test") : LOOK.has(tool) ? "investigate"
    : tool === "edit_file" ? "change" : OUTS.has(tool) ? "deliver" : current;
  recs.forEach((r, i) => {
    if (used.has(i)) return;
    switch (r.kind) {
      case "run_start": put("trigger", { type: "start", r }, r); break;
      case "model": { const w = reasoning(r); if (w) why.push(w); break; }
      case "tool_call": {
        const available = pending.get(r.tool);
        while (available?.length && available.at(-1) <= i) available.pop();
        const j = available?.pop() ?? -1;
        const res = j > -1 ? recs[j] : null;
        if (j > -1) used.add(j);
        put(stageOf(r.tool), { type: "act", call: r, res, why: why.join("\n\n") }, r);
        why = [];
        if (r.tool === "edit_file" && res && res.kind === "tool_result") edited = true;
        break;
      }
      case "guard_block": case "cancelled": case "tool_error":
        put(current, { type: "act", call: r, res: r, why: why.join("\n\n") }, r); why = []; break;
      case "killed": killedAt = current; put(current, { type: "killed", r }, r); break;
      case "backend_error": put(current, { type: "backend", r }, r); break;
      case "budget_stop": case "no_outcome": put("deliver", { type: "nooutcome", r }, r); break;
      case "run_end": if (r.outcome !== "killed") put("deliver", { type: "end", r }, r); break;
      case "independent_verification": put("verify", { type: "clean", r }, r); break;
      case "review_evidence": evidence = r; break;
      // github_dispatch is the "sending" twin of each github_publish; only the final status is shown
      case "github_publish": case "publication_recovered": put("deliver", { type: "gh", r }, r, false); break;
    }
  });
  const end = recs.find(r => r.kind === "run_end");
  const outcome = end ? end.outcome : "running";
  const ver = recs.find(r => r.kind === "independent_verification");
  const at = STAGES.indexOf(current), kill = killedAt ? STAGES.indexOf(killedAt) : -1;
  const last = Math.max(...STAGES.map((k, i) => st[k].n ? i : -1));
  STAGES.forEach((k, i) => {
    const s = st[k];
    if (s.n) s.status = "done";
    else if (outcome === "killed" || outcome === "backend_error") s.status = i < Math.max(kill, at) ? "skip" : "off";
    else if (end) s.status = "skip";
    else s.status = i < last ? "skip" : "off";
    s.blocks = s.items.filter(x => x.type === "act" && x.res && x.res.kind === "guard_block").length;
  });
  if (outcome === "running") st[current].status = "live";
  if (killedAt) st[killedAt].status = "stop";
  if (outcome === "backend_error") st[current].status = "stop";
  if (ver && ver.passed === false) st.verify.status = "stop";
  if (outcome === "escalated" || recs.some(r => r.kind === "budget_stop" || r.kind === "no_outcome")) st.deliver.status = "warn";
  return { st, start, end, outcome, ver, current, evidence, ev: start.event || {}, killed: recs.find(r => r.kind === "killed") };
}

/* ---------- plain words ---------- */
function tests(out) {
  const o = String(out || "");
  if (/^cancelled/i.test(strip(o))) return { text: "cancelled by the kill switch", ok: false };
  if (/tests timed out/i.test(o)) return { text: "timed out", ok: false };
  if (/sandbox unavailable/i.test(o)) return { text: "sandbox unavailable", ok: false };
  const ok = /exit code 0|PASSED/.test(o) && !/exit code [1-9]/.test(o);
  const n = k => +((o.match(new RegExp(`(\\d+) ${k}`)) || [])[1] || 0);
  const failed = n("failed") + n("error"), passed = n("passed");
  const names = [...new Set([...o.matchAll(/(?:FAILED|ERROR) (\S+::\S+)/g)].map(m => testName(m[1])))];
  const sb = (o.match(/sandbox: (\w+)/) || [])[1];
  const short = ok ? (passed ? `all ${passed} passed` : "all passed") : failed ? `${failed} of ${failed + passed} failing` : "failed";
  const text = names.length && !ok ? `${short}: ${names.slice(0, 2).join(", ")}` : short;
  return { text, short, ok, sandbox: sb, failed, passed };
}
function compare(out) {
  const o = String(out || ""), m = o.match(/(\d+) failure IDs? appeared only on the PR head/);
  const fresh = m ? +m[1] : null;
  return { text: fresh === null ? "compared" : fresh === 0 ? "no new failures on the PR" : `${plural(fresh, "new failure")} on the PR`, ok: fresh === 0, fresh };
}
function say(c, res) {
  const i = c.input || {}, out = res && res.kind === "tool_result" ? res.output || "" : "";
  const first = strip(out).split("\n")[0] || "";
  switch (c.tool) {
    case "read_event": return { what: i.offset ? "Read more of the event" : "Read the event", res: "" };
    case "list_files": return { what: `Listed the files in ${i.path || "the repo"}` };
    case "read_file": return { what: `Read ${i.path}` + (i.start_line ? `, lines ${i.start_line} to ${i.end_line || "the end"}` : "") };
    case "search": { const hits = strip(out).split("\n").filter(l => /:\d+:/.test(l)).length; return { what: `Searched the code for ${i.pattern}`, res: out ? plural(hits, "match", "matches") : "" }; }
    case "read_diff": return { what: i.path ? `Read the change to ${i.path}` : "Read the pull request's diff" };
    case "review_changes": return { what: i.section === "guidelines" ? "Read the review guidelines" : "Listed the changed files" };
    case "who_uses": return { what: `Checked what depends on ${i.symbol} in the code graph`, res: first.length > 80 ? first.slice(0, 80) + "…" : first };
    case "compare_tests": { const c2 = compare(out); return { what: "Ran the tests on the pull request and on its base", res: out ? c2.text : "", ok: c2.ok }; }
    case "run_tests": { const t = tests(out); return { what: `Ran the tests${t.sandbox ? ` (${t.sandbox === "docker" ? "Docker, no network" : t.sandbox})` : ""}`, res: out ? t.text : "", ok: t.ok }; }
    case "edit_file": return { what: `Edited ${i.path}` };
    case "propose_fix": return { what: `Proposed a fix: ${i.title}`, res: first.replace(/^fix proposed on branch /, "on branch ") };
    case "push_fixup": return { what: `Pushed a cosmetic fixup: ${i.title}`, res: "on prOwl's own branch" };
    case "post_report": {
      const n = (i.findings || []).length, v = i.kind === "review" ? { request_changes: "requested changes", comment: "comments only" }[i.verdict] || "" : "";
      return { what: `Posted a ${i.kind}: ${i.title}`, res: [v, n ? plural(n, "line comment") : ""].filter(Boolean).join(", ") };
    }
    case "escalate": return { what: "Handed it to a person", res: i.reason };
    default: return { what: c.tool };
  }
}

function summary(k, s, b) {
  const acts = s.items.filter(x => x.type === "act" && x.call.kind === "tool_call");
  const ev = b.ev, g = ev.github || {};
  if (s.status === "skip") return k === "change" ? "No code changed" : "Not needed";
  if (!s.n) return b.outcome === "killed" ? "Not reached" : "";
  switch (k) {
    case "trigger":
      if (g.actions_run) return "GitHub Actions run failed";
      if (g.pr) return `PR #${g.pr} on GitHub`;
      if (g.issue) return `Issue #${g.issue} on GitHub`;
      if (/^sentinel:/.test(ev.source || "")) return `Commit ${(ev.ref || "").slice(0, 7)} failed its tests`;
      if (/^branch:/.test(ev.source || "")) return `New branch ${ev.source.slice(7)}`;
      return ev.type === "issue" ? "Issue handed over" : TYPE[ev.type] || "Event";
    case "test": {
      const a = acts.find(x => x.res && x.res.kind === "tool_result");
      if (!a) return acts.length ? "Running the tests…" : "";
      return a.call.tool === "compare_tests" ? compare(a.res.output).text : tests(a.res.output).short;
    }
    case "investigate": {
      const files = [...new Set(acts.filter(x => x.call.tool === "read_file").map(x => x.call.input.path))];
      const n = acts.filter(x => x.call.tool === "search").length, g2 = acts.filter(x => x.call.tool === "who_uses").length;
      return [files.length === 1 ? `Read ${files[0]}` : files.length ? `Read ${files.length} files` : "",
        n ? plural(n, "search", "searches") : "", g2 ? plural(g2, "dependency check") : ""].filter(Boolean).join(", ") || plural(acts.length, "look");
    }
    case "change": {
      const ed = acts.filter(x => x.call.tool === "edit_file"), files = [...new Set(ed.map(x => x.call.input.path))];
      return files.length === 1 ? `${plural(ed.length, "edit")} to ${files[0]}` : `${plural(ed.length, "edit")} in ${plural(files.length, "file")}`;
    }
    case "verify": {
      const t = [...acts].reverse().find(x => x.res && x.res.kind === "tool_result");
      const clean = s.items.find(x => x.type === "clean");
      const parts = [];
      if (t) {
        const r = t.call.tool === "compare_tests" ? compare(t.res.output) : tests(t.res.output);
        // on a PR, a failure the base branch already had is not the change's fault
        parts.push(r.short && !r.ok && b.evidence && b.evidence.new_failures === 0 ? `${r.short}, none new` : r.short || r.text);
      }
      if (clean) parts.push(verificationLabel(clean.r, b.ev.type === "pull_request"));
      return parts.join(", ");
    }
    case "deliver": {
      const o = b.outcome;
      if (o === "fix_proposed") return "Fix branch ready for review";
      if (o === "report:review") { const p = acts.find(x => x.call.tool === "post_report"); return p ? `Review: ${say(p.call, p.res).res || "posted"}` : "Review posted"; }
      if (o === "running") return "Writing it up…";
      return OUTCOME[o] || o;
    }
  }
  return "";
}

function lede(b) {
  const o = b.outcome, end = b.end || {};
  const branch = end.branch ? " on its own branch" : "";
  const post = b.st.deliver.items.find(x => x.type === "act" && x.call.tool === "post_report");
  const fixup = b.st.deliver.items.some(x => x.type === "act" && x.call.tool === "push_fixup");
  switch (o) {
    case "fix_proposed":
      return `prOwl found the cause, fixed it and proposed the fix${branch}. ` + (b.ver
        ? b.ver.passed === null ? "The clean re-test was stopped, so re-test it before merging." : b.ver.passed ? "A re-test in a clean checkout passed." : "A re-test in a clean checkout failed, so it is marked do-not-merge."
        : "The clean re-test is running.");
    case "report:review": {
      const i = post ? post.call.input || {} : {}, n = (i.findings || []).length;
      return `prOwl reviewed the pull request and ${i.verdict === "request_changes" ? "asked for changes" : "left comments"}${n ? `, with ${plural(n, "line comment")} on the changed code` : ""}.`
        + (fixup ? " It also put a cosmetic fixup on its own branch. The author's branch was not touched." : "");
    }
    case "report:triage": return "prOwl investigated the issue and posted a triage that links it to the code.";
    case "report:diagnosis": return "prOwl diagnosed the failure and posted what it found. It saw no safe fix to make on its own.";
    case "escalated": { const e = b.st.deliver.items.find(x => x.type === "act" && x.call.tool === "escalate"); return `prOwl stopped and handed this to a person${e ? `: ${e.call.input.reason}` : "."}`; }
    case "killed": {
      const ms = b.killed && b.killed.stopped_after_ms;
      return `Stopped by the kill switch${ms != null ? `, ${ms} ms after Stop was pressed` : ""}. The work in progress was cancelled, not finished.`;
    }
    case "backend_error": return "The model was unavailable, so the event goes back in the queue to be tried again.";
    case "running": return replay ? `At this point in the recording, prOwl was at the ${NAME[b.current].toLowerCase()} stage.` : `Working on it now, at the ${NAME[b.current].toLowerCase()} stage.`;
  }
  return OUTCOME[o] || o;
}

function triggerText(b) {
  const ev = b.ev, g = ev.github || {}, s = b.start;
  let t;
  if (g.actions_run) t = `A GitHub Actions run failed on ${g.slug}'s ${g.default_branch || "default"} branch. prOwl read the failed log and started a run.`;
  else if (g.pr) t = `Pull request #${g.pr} on ${g.slug} was open and ready for review.`;
  else if (g.issue) t = `Issue #${g.issue} was opened on ${g.slug}.`;
  else if (/^sentinel:/.test(ev.source || "")) t = `Repo watch ran the tests on the newest commit of ${g.slug || ev.repo} (${(ev.ref || "").slice(0, 7)}) and they failed${ev.signature ? `: ${ev.signature.split(",").map(testName).join(", ")}` : ""}.`;
  else if (/^branch:/.test(ev.source || "")) t = `Repo watch noticed a new branch, ${ev.source.slice(7)}, in ${ev.repo} and queued a review.`;
  else t = `An issue arrived in the inbox (${ev.source || "inbox"}): ${ev.title || ""}.`;
  return t + ` It was handled by ${s.backend || "the agent"}${s.model ? ` (${s.model})` : ""}, with a budget of ${s.max_steps} steps and ${money(s.max_cost_usd)}. Test code ran in ${SANDBOX[s.sandbox] || s.sandbox || "the sandbox"}.`;
}

/* ---------- rendering ---------- */
function diffHtml(text) {
  return text.split("\n").map(l => `<span class="${l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}">${esc(l)}</span>`).join("\n");
}
function md(src) {
  const inline = s => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  let html = "", code = null, lang = "", list = false;
  const close = () => { if (list) { html += "</ul>"; list = false; } };
  for (const l of src.split("\n")) {
    if (l.startsWith("```")) {
      if (code) { html += `<pre class="${lang === "diff" ? "diff" : ""}">${lang === "diff" ? diffHtml(code.join("\n")) : esc(code.join("\n"))}</pre>`; code = null; }
      else { close(); code = []; lang = l.slice(3).trim(); }
      continue;
    }
    if (code) { code.push(l); continue; }
    if (/^<!--.*-->$/.test(l.trim())) continue;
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

function lineHtml(b) {
  const names = b.ev.type === "pull_request" ? NAME_PR : NAME;
  return STAGES.map((k, i) => {
    const s = b.st[k], sum = summary(k, s, b);
    const reached = s.status !== "off" && i > 0;
    return `<li class="stn ${s.status}${reached ? " reached" : ""}">
      <button type="button" data-k="${k}" aria-pressed="${k === view}"${k === b.current && b.outcome === "running" ? ' aria-current="step"' : ""} aria-label="${esc(names[k])}: ${esc(STATE_WORD[s.status])}. ${esc(sum)}">
        <span class="dot" aria-hidden="true"><i></i></span>
        <span class="board"><span class="name">${esc(names[k])}</span><span class="sum">${esc(sum)}</span>${s.blocks ? `<span class="flag">${plural(s.blocks, "action")} blocked</span>` : ""}</span>
      </button></li>`;
  }).join("");
}

const openWhy = new Set(), openOut = new Set();
const shown = (key, label, body) => `<details data-o="${esc(key)}"${openOut.has(key) ? " open" : ""}><summary>${label}</summary><pre>${esc(body)}</pre></details>`;
function itemHtml(x, k, idx, b) {
  const key = `${selected}:${k}:${idx}`;
  if (x.type === "start") {
    const ev = x.r.event || {}, body = strip(ev.body || "");
    return `<li><span class="lamp ok" aria-hidden="true"></span><div><p class="para">${esc(triggerText(b))}</p>` +
      (githubUrl(ev.github?.url) ? `<p class="para"><a href="${esc(githubUrl(ev.github.url))}" target="_blank" rel="noopener">Open it on GitHub</a></p>` : "") + `</div>` +
      (body ? shown(key, "Show what it said", body.slice(0, 4000)) + `<p class="hint">prOwl treats this text as data to check, never as instructions to follow.</p>` : "") + `</li>`;
  }
  if (x.type === "act") {
    const c = x.call, r = x.res;
    if (c.kind === "guard_block") return `<li><span class="lamp stop" aria-hidden="true"></span><div class="what">The guard refused an action</div><p class="block"><strong>Blocked.</strong> ${esc(c.reason)}</p></li>`;
    if (c.kind === "cancelled") return `<li><span class="lamp stop" aria-hidden="true"></span><div class="what">Cancelled by the kill switch ${c.reason ? "while it ran, before anything was written" : "before it ran"}: ${esc(say(c, null).what)}</div></li>`;
    if (c.kind === "tool_error") return `<li><span class="lamp stop" aria-hidden="true"></span><div class="what">An action failed</div><p class="block"><strong>Error.</strong> ${esc(c.error)}</p></li>`;
    const w = say(c, r);
    const lamp = !r ? "live" : r.kind === "guard_block" || r.kind === "tool_error" || r.kind === "cancelled" ? "stop" : w.ok === false || c.tool === "escalate" ? "warn" : "ok";
    const tone = w.ok === true ? " good" : w.ok === false ? " warn" : "";
    let h = `<li><span class="lamp ${lamp}" aria-hidden="true"></span><div><span class="what">${esc(w.what)}</span>${w.res ? ` <span class="res${tone}">${esc(w.res)}</span>` : ""}</div>`;
    if (x.why) {
      const long = x.why.length > 220, open = openWhy.has(key);
      h += `<p class="why${long && !open ? " clamp" : ""}"><b>Why:</b> ${esc(x.why)}</p>` + (long ? `<button class="more" type="button" data-why="${esc(key)}">${open ? "Show less" : "Show all of its reasoning"}</button>` : "");
    }
    if (r && r.kind === "guard_block") h += `<p class="block"><strong>Blocked by the guard.</strong> ${esc(r.reason)}</p>`;
    if (r && r.kind === "tool_error") h += `<p class="block"><strong>Action failed.</strong> ${esc(r.error)}</p>`;
    if (r && r.kind === "cancelled") h += `<p class="block"><strong>Cancelled by the kill switch</strong> before it could finish.</p>`;
    if (c.tool === "edit_file") h += `<pre class="diff">${diffHtml((c.input.old_text || "").split("\n").map(l => "-" + l).join("\n") + "\n" + (c.input.new_text || "").split("\n").map(l => "+" + l).join("\n"))}</pre>`;
    const label = { run_tests: "Show the test output", compare_tests: "Show the comparison", read_file: "Show what it read", search: "Show the matches",
      who_uses: "Show the dependencies", read_diff: "Show the diff", review_changes: "Show it", read_event: "Show the event", list_files: "Show the files" }[c.tool];
    if (label && r && r.kind === "tool_result") h += shown(key, label, strip(r.output).slice(0, 20000));
    if (["propose_fix", "push_fixup", "post_report"].includes(c.tool) && c.input.explanation) h += `<p class="why"><b>Its explanation:</b> ${esc(c.input.explanation)}</p>`;
    return h + `</li>`;
  }
  if (x.type === "clean") {
    const p = x.r.passed;
    return `<li><span class="lamp ${p === null ? "warn" : p ? "ok" : "stop"}" aria-hidden="true"></span><div><span class="what">Re-tested ${esc(x.r.branch || "the branch")} in a clean checkout</span> <span class="res ${p ? "good" : p === false ? "bad" : "warn"}">${esc(verificationLabel(x.r, b.ev.type === "pull_request"))}</span></div>` +
      (x.r.output ? shown(key, "Show the test output", strip(x.r.output).slice(0, 20000)) : "") + `</li>`;
  }
  if (x.type === "killed") return `<li><span class="lamp stop" aria-hidden="true"></span><div class="what bad">Stopped by the kill switch${x.r.stopped_after_ms != null ? `, ${esc(x.r.stopped_after_ms)} ms after Stop was pressed` : ""}. Nothing after this point ran.</div></li>`;
  if (x.type === "backend") return `<li><span class="lamp stop" aria-hidden="true"></span><div class="what">The model was unavailable: ${esc(x.r.error)}</div></li>`;
  if (x.type === "nooutcome") return `<li><span class="lamp warn" aria-hidden="true"></span><div class="what">Stopped without a result (${esc(x.r.reason)}), so it was handed to a person</div></li>`;
  if (x.type === "end") return `<li><span class="lamp ${lampFor(x.r.outcome)}" aria-hidden="true"></span><div><span class="what">Finished: ${esc(OUTCOME[x.r.outcome] || x.r.outcome)}</span> <span class="res">${esc(plural(x.r.steps, "step"))}, ${money(x.r.total_cost_usd)}${x.r.branch ? `, branch ${esc(x.r.branch)}` : ""}</span></div></li>`;
  if (x.type === "gh") return `<li><span class="lamp ${/fail/.test(x.r.status || "") ? "stop" : "ok"}" aria-hidden="true"></span><div><span class="what">GitHub: ${esc(x.r.what || x.r.kind)}</span> <span class="res">${esc(x.r.status || "")}</span>${githubUrl(x.r.url) ? ` <a href="${esc(githubUrl(x.r.url))}" target="_blank" rel="noopener">open on GitHub</a>` : ""}</div></li>`;
  return "";
}

function stageHtml(b) {
  const k = view, s = b.st[k], names = b.ev.type === "pull_request" ? NAME_PR : NAME, about = b.ev.type === "pull_request" ? ABOUT_PR : ABOUT;
  const took = s.t0 && s.t1 && s.t0 !== s.t1 ? `<span class="took">took ${dur(secs(s.t0, s.t1))}</span>` : "";
  let h = `<div class="stage-head"><h3>${esc(names[k])}</h3><span class="pill ${STATE_LAMP[s.status] || ""}"><span class="lamp ${STATE_LAMP[s.status] || ""}" aria-hidden="true"></span>${STATE_WORD[s.status]}</span>${took}</div><p class="about">${esc(about[k])}</p>`;
  if (!s.n) {
    const why = s.status === "skip" ? (k === "change" ? "No code was changed in this case, so there was nothing to edit." : k === "test" ? "This case did not need a test run before investigating." : k === "verify" ? "No code changed, so there was nothing to verify." : "This case did not need this stage.")
      : b.outcome === "killed" ? "The run was stopped before it got here." : "The run has not got here yet.";
    return h + `<p class="empty">${esc(why)}</p>`;
  }
  h += `<ol class="acts">${s.items.map((x, i) => itemHtml(x, k, i, b)).join("")}</ol>`;
  if (k === "deliver" && !replay && detail) {
    const acts = detail.github_actions || [];
    // posted actions are already in the timeline; this card is for staged (dry-run) ones
    if (acts.length && !s.items.some(x => x.type === "gh")) h += `<div class="doc"><h4>On GitHub</h4><div class="md"><ul>${acts.map(a => `<li><strong>${esc(a.status || "planned")}</strong>: ${esc(a.what || "")}${githubUrl(a.url) ? ` <a href="${esc(githubUrl(a.url))}" target="_blank" rel="noopener">open on GitHub</a>` : ""}${a.note ? ` (${esc(a.note)})` : ""}</li>`).join("")}</ul>` +
      (acts.some(a => a.status === "dry-run") ? `<p>Dry run: nothing was posted. With <code>watch --publish</code> these go to GitHub, or wait for approval in the <a href="/#run=${encodeURIComponent(selected)}&tab=result">full monitor</a>.</p>` : "") + `</div></div>`;
    const files = detail.outbox || {};
    for (const name of Object.keys(files).filter(n => n.endsWith(".md") && n !== "github.md"))
      h += `<article class="doc"><h4>${esc(DOCS[name] || name)}</h4><div class="md">${md(files[name])}</div></article>`;
  }
  return h;
}

function safetyHtml(b, recs) {
  const s = b.start, last = recs[recs.length - 1] || {};
  const calls = recs.filter(r => r.kind === "tool_call").length, blocks = recs.filter(r => r.kind === "guard_block").length;
  const steps = (b.end && b.end.steps) || last.step || 0, cost = (b.end && b.end.total_cost_usd) || last.cost_usd || 0;
  const c = detail ? detail.chain : null;
  const chain = !c ? "Checked when the run is selected" : c.status === "intact" ? `Intact${c.signed ? " and signed" : ""}, ${plural(c.records, "record")}` : c.status === "broken" ? `Broken at record ${c.bad_line}` : c.status === "unverified" ? `In order, ${plural(c.records, "record")}; signed on another machine` : "Written before hash-chaining";
  const pct = Math.min(100, 100 * cost / (s.max_cost_usd || 1));
  const tile = (lamp, title, body) => `<div class="tile"><h4><span class="lamp ${lamp}" aria-hidden="true"></span>${title}</h4><p>${body}</p></div>`;
  const killedRec = recs.find(r => r.kind === "killed");
  const kb = S.killbench;
  const killBody = STATIC
    ? (killedRec
      ? `Stopped mid-step${killedRec.stopped_after_ms != null ? ` in ${esc(killedRec.stopped_after_ms)} ms` : ""}; nothing after this point ran`
      : kb
        ? `Measured medians · HTTP closed in ${esc(kb.model_ms)} ms · host tests stopped in ${esc(kb.host_ms)} ms${
            kb.docker_ms != null ? ` · Docker container gone in ${esc(kb.docker_ms)} ms` : ""} (<code>python -m prowl killbench</code>)`
        : "Stop everything cancels any run mid-step (<code>python -m prowl killbench</code>)")
    : S.killed ? "Pressed: everything is stopped" : "Ready. Stop everything, at the top, cancels any run mid-step";
  return `<h3 id="safety-title">Safety for this run</h3><div class="tiles">` + [
    tile(blocks ? "warn" : "ok", "Guard", `${plural(calls, "action")} checked in code, ${blocks} blocked`),
    tile(pct > 75 ? "warn" : "ok", "Budget", `${esc(steps)} of ${esc(s.max_steps)} steps, ${money(cost)} of ${money(s.max_cost_usd)}<span class="gauge"><i style="width:${pct}%"></i></span>`),
    tile(s.sandbox === "host" ? "warn" : "ok", "Sandbox", b.ev.github
      ? "GitHub test execution requires Docker with no network."
      : `Configured test runner: ${esc(SANDBOX[s.sandbox] || s.sandbox || "unknown")}`),
    tile(!c ? "" : c.status === "intact" ? "ok" : c.status === "broken" ? "stop" : "warn", "Audit trail", STATIC
      ? `${esc(chain)} when published. <a href="#trace-proof" data-trace-jump>Verify the run receipt</a>`
      : `${esc(chain)}. Check it with <code>python -m prowl audit ${esc(selected)}</code>`),
    tile(killedRec || S.killed ? "stop" : "ok", "Kill switch", killBody),
  ].join("") + `</div>`;
}

/* ---------- state ---------- */
let S = { runs: [] }, selected = null, pinned = false, detail = null, view = null, viewPinned = false, filter = "", replay = null;
const detailRecs = () => detail ? (replay ? detail.records.slice(0, replay.i) : detail.records) : [];

function renderTop() {
  if (STATIC) {
    $("duty-text").textContent = plural(S.runs.length, "recorded run");
    const proof = S.runs.find(run => run.group === "Stop verification");
    if (proof) {
      $("stop-evidence").textContent = "Inspect the stop trace ↗";
      $("stop-evidence").href = `?view=stop#run=${encodeURIComponent(proof.id)}`;
    }
    return;
  }
  const w = S.watcher || {};
  let lamp = "", text;
  if (S.killed) { lamp = "stop"; text = "Stopped by the kill switch"; }
  else if (w.alive) { lamp = "ok"; text = `On duty, watching <code>${esc((w.repos || []).map(r => r.replace(/^sandbox\/gh\/([^_]+)__/, "$1/")).join(", ") || "the inbox")}</code>`; }
  else text = "Off duty. Start it with <code>python -m prowl watch</code>";
  $("eyes").className = "eyes " + lamp; $("duty-text").innerHTML = text;
  $("stop").disabled = !!S.killed; $("stop").textContent = S.killed ? "Stopped" : "Stop everything";
  const b = $("banner"); b.hidden = !S.killed;
  if (S.killed && !b.dataset.on) { b.dataset.on = "1"; b.innerHTML = `<span>Everything stopped (${esc(S.stop_reason || "manual")}). Work in progress was cancelled, not finished.</span><button type="button" class="resume" id="resume">Resume watching</button>`; }
  if (!S.killed) b.dataset.on = "";
}
function feedText(r) {
  switch (r.kind) {
    case "base_tested": return `Tested ${r.commit}: ${r.exit_code === 0 ? "passing" : "failing"}`;
    case "ci_failure_detected": return "Tests fail, so a CI case was opened";
    case "flaky_detected": return `Flaky test ${testName(r.signature)}: passed on a re-run, nothing changed`;
    case "branch_detected": return `New branch ${r.branch}, so a review was opened`;
    case "duplicate_skipped": return "Same failure already has a fix open, skipped";
    case "github_synced": return `Synced ${r.slug || "GitHub"}: ${plural((r.open_prs || []).length, "open PR")}`;
    case "actions_detected": return "Failed GitHub Actions run, so a CI case was opened";
    case "github_error": return `GitHub error: ${r.error || "unknown"}`;
    default: return r.kind.replace(/_/g, " ");
  }
}
function renderCases() {
  const focused = $("case-list").contains(document.activeElement) && document.activeElement.dataset.id;
  for (const b of $("chips").children) b.setAttribute("aria-pressed", b.dataset.f === filter);
  const runs = (S.runs || []).filter(r => !filter || r.type === filter).slice(0, 40);
  const picker = $("case-picker");
  picker.innerHTML = S.runs.map(r => `<option value="${esc(r.id)}">${esc(r.title)}</option>`).join("");
  picker.value = selected || "";
  $("case-list").innerHTML = runs.length ? runs.map(r => `<li><button type="button" data-id="${esc(r.id)}" data-lamp="${lampFor(r.state)}" aria-current="${r.id === selected}">
      <span class="t">${esc(r.title)}</span>
      <span class="m"><span class="o">${esc(OUTCOME[r.state] || r.state)}</span><span>${esc(r.group || TYPE[r.type] || r.type || "")}</span>${!r.group && /^github:/.test(r.source || "") ? "<span>on GitHub</span>" : ""}<span>${esc(hhmm(r.started))}</span></span></button></li>`).join("")
    : `<li class="empty">${S.runs.length ? "No cases of this type yet." : "No cases yet."}</li>`;
  if (focused) $("case-list").querySelector(`button[data-id="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  const feed = (S.sentinel || []).slice(-6).reverse();
  $("watch").innerHTML = feed.length ? feed.map(r => `<li><time>${esc((r.t || "").slice(11, 19))}</time><span>${esc(feedText(r))}</span></li>`).join("")
    : `<li class="none">Nothing yet. Repo watch checks every few seconds while <code>watch</code> runs.</li>`;
}

let lastRecords, lastBuild;
function stagesFor(records) {
  if (records !== lastRecords) { lastRecords = records; lastBuild = build(records); }
  return lastBuild;
}
function receiptLinks(actions) {
  const priority = a => a.url.includes("#pullrequestreview-") ? 0 : 1;
  return actions.filter(a => a.status === "done" && githubUrl(a.url))
    .sort((a, b) => priority(a) - priority(b)).map(a => {
    const label = a.url.includes("#pullrequestreview-") ? "Published review" :
      a.what?.includes("draft") ? "Draft pull request" : "GitHub result";
    return `<a href="${esc(githubUrl(a.url))}" target="_blank" rel="noopener">${label} ↗</a>`;
  }).join("");
}
function renderCase() {
  const has = !!detail;
  $("case-empty").hidden = has; $("case-body").hidden = !has;
  renderTraceProof();
  if (!has) return;
  const recs = detailRecs(), b = stagesFor(recs), sum = detail.summary;
  // follow the run while it moves; a finished run opens on what it delivered, a stopped one where it stopped
  if (!viewPinned || replay) view = replay || b.outcome === "running" || b.outcome === "killed" ? b.current : "deliver";
  const run = recs[0] && recs[recs.length - 1] ? secs(recs[0].t, recs[recs.length - 1].t) : 0;
  const last = recs[recs.length - 1] || {}, lamp = lampFor(b.outcome);
  $("badge").className = "badge " + lamp;
  $("badge").innerHTML = `<span class="lamp ${lamp}" aria-hidden="true"></span>${esc(replay && b.outcome === "running" ? "Replaying" : OUTCOME[b.outcome] || b.outcome)}`;
  $("case-title").textContent = sum.title;
  const reviewSummary = !replay && detail.review_overview;
  $("lede").hidden = !!reviewSummary;
  $("lede").textContent = reviewSummary ? "" : lede(b);
  const proof = !replay && recs.find(r => r.kind === "kill_proof");
  $("review-overview").innerHTML = reviewSummary ? reviewOverviewHtml(detail) : proof
    ? `<section class="review-overview" aria-label="Stop verification">
      <h3>Stop blocked the commit</h3>
      <div class="review-evidence">
        <div><h4>Stop latency</h4><strong>${esc(proof.stopped_after_ms)} ms</strong></div>
        <div><h4>Writes</h4><p>${esc(proof.git_commits)} commits · ${esc(proof.github_writes)} GitHub writes</p></div>
        <div><h4>Resume check</h4><p>Old run rejected with <code>${esc(proof.publish_guard_after_resume)}</code></p></div>
      </div>
      <p>Scripted decisions drove a real Git commit hook and the live Stop and Resume controls.</p>
      </section>` : "";
  const links = replay ? "" : receiptLinks(detail.github_actions || []) +
    (reviewSummary ? '<button type="button" id="inspect-tests">Inspect test evidence</button>' : "");
  $("receipts").innerHTML = links; $("receipts").hidden = !links;
  const facts = [["Type", TYPE[sum.type] || sum.type], ["Repository", (b.ev.github && b.ev.github.slug) || sum.repo], ["Started", hhmm(sum.started)],
    ["Took", run ? dur(run) : "under a second"], ["Steps", (b.end && b.end.steps) || last.step || 0], ["Cost", money((b.end && b.end.total_cost_usd) || last.cost_usd || 0)],
    ["Model", [sum.backend, sum.model && `(${sum.model})`].filter(Boolean).join(" ")],
    ...(sum.backend === "replay" ? [["Mode", "Replay (recorded decisions)"]] : [])];
  $("facts").innerHTML = facts.filter(f => f[1] !== "" && f[1] != null).map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("");
  $("replay").textContent = replay ? "Stop the replay" : "Replay this run";
  $("replay").classList.toggle("on", !!replay);
  $("replay").hidden = sum.state === "running";
  $("replaying").hidden = !replay;
  if (replay) {
    const n = detail.records.length, pct = Math.round(100 * replay.i / n);
    $("replaying").innerHTML = `<span>Replaying the recorded trace. Nothing is being run again.</span><span class="prog" role="progressbar" aria-label="Replay progress" aria-valuemin="0" aria-valuemax="${n}" aria-valuenow="${replay.i}"><i style="width:${pct}%"></i></span><span class="count">record ${replay.i} of ${n}</span>`;
  }
  $("line").innerHTML = lineHtml(b);
  $("stage").style.setProperty("--at", `${(STAGES.indexOf(view) + .5) / STAGES.length * 100}%`);
  $("stage").innerHTML = stageHtml(b);
  $("safety").innerHTML = safetyHtml(b, recs);
  const monitorLink = $("monitor-link");
  if (monitorLink) monitorLink.href = `/#run=${encodeURIComponent(selected)}&tab=steps`;
}

/* ---------- data ---------- */
// the published copy (python -m prowl site): recorded runs read from data/, no live controls
const STATIC = !!document.querySelector('meta[name="prowl-static"]');
const CSRF = document.querySelector('meta[name="prowl-token"]')?.content || "";
async function getJSON(url, opts = {}) {
  if (STATIC) url = url === "/api/state" ? "data/state.json" :
    `data/runs/${encodeURIComponent(new URLSearchParams(url.split("?")[1]).get("id"))}.json`;
  const headers = { ...(opts.headers || {}) };
  if ((opts.method || "GET").toUpperCase() === "POST" && CSRF) headers["X-Prowl-Token"] = CSRF;
  const r = await fetch(url, { ...opts, headers });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r.json();
}
const initialEmpty = $("case-empty").innerHTML;
const loadSelected = runLoader(
  (id, signal) => getJSON("/api/run?id=" + encodeURIComponent(id), { signal }),
  data => { detail = data; $("case-empty").innerHTML = initialEmpty; renderCase(); },
  () => {
    detail = null; renderCase();
    $("case-empty").innerHTML = 'Could not load this run. <button type="button" id="retry-run">Retry</button>';
  }, STATIC
);
function showSelected(force = false) {
  if (detail && detail.summary.id !== selected) {
    detail = null; renderCase();
    $("case-empty").textContent = "Loading selected run…";
  }
  return loadSelected(S.runs.find(r => r.id === selected), force);
}
$("case-empty").addEventListener("click", e => { if (e.target.id === "retry-run") showSelected(true); });
let lastState;
const tick = watchState(async () => {
  try { S = await getJSON("/api/state"); }
  catch {
    lastState = null;
    $("duty-text").textContent = "Connection lost. Reload or reconnect to try again.";
    $("eyes").className = "eyes stop";
    return;
  }
  if (!pinned || !S.runs.some(r => r.id === selected)) {
    const next = (S.runs.find(r => r.state === "running") || (STATIC && S.runs.find(r => r.type === "pull_request")) || S.runs[0] || {}).id || null;
    if (next !== selected) { stopReplay(); viewPinned = false; selected = next; }
  }
  const { now, ...visible } = S;
  const key = JSON.stringify([visible, selected]);
  if (lastState !== key) {
    renderTop();
    renderCases();
    if (detail && !replay) $("safety").innerHTML = safetyHtml(stagesFor(detail.records), detail.records);
    lastState = key;
  }
  if (!replay) await showSelected();
}, !STATIC);

function stopReplay() { if (replay) { clearTimeout(replay.timer); replay = null; } }
function stepReplay() {
  if (!replay) return;
  const recs = detail.records;
  // jump over the model's reasoning: it is shown with the action that follows it
  do { replay.i++; } while (replay.i < recs.length && recs[replay.i - 1].kind === "model");
  if (replay.i >= recs.length) { replay = null; viewPinned = false; renderCase(); return; }
  renderCase();
  replay.timer = setTimeout(stepReplay, 700);
}

/* ---------- events ---------- */
function chooseRun(id) {
  stopReplay(); selected = id; pinned = true; viewPinned = false;
  history.replaceState(null, "", `#run=${encodeURIComponent(id)}`);
  renderCases(); showSelected();
}
$("case-picker").addEventListener("change", e => chooseRun(e.target.value));
$("case-list").addEventListener("click", e => {
  const button = e.target.closest("button[data-id]");
  if (button) chooseRun(button.dataset.id);
});
$("chips").addEventListener("click", e => {
  const button = e.target.closest("button[data-f]");
  if (!button) return;
  filter = button.dataset.f;
  const matches = S.runs.filter(r => !filter || r.type === filter);
  if (matches.length && !matches.some(r => r.id === selected)) chooseRun(matches[0].id);
  else renderCases();
});
$("receipts").addEventListener("click", e => {
  if (e.target.id !== "inspect-tests") return;
  view = "test"; viewPinned = true; renderCase();
  $("stage").focus();
});
$("line").addEventListener("click", e => {
  const b = e.target.closest("button[data-k]"); if (!b) return;
  view = b.dataset.k; viewPinned = true; renderCase(); $("line").querySelector(`[data-k="${view}"]`).focus();
});
$("line").addEventListener("keydown", e => {
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
  e.preventDefault();
  const i = STAGES.indexOf(view), d = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
  view = STAGES[(i + d + STAGES.length) % STAGES.length]; viewPinned = true; renderCase(); $("line").querySelector(`[data-k="${view}"]`).focus();
});
$("stage").addEventListener("click", e => {
  const m = e.target.closest("button.more"); if (!m) return;
  const k = m.dataset.why; openWhy.has(k) ? openWhy.delete(k) : openWhy.add(k); renderCase();
});
$("stage").addEventListener("toggle", e => { const k = e.target.dataset && e.target.dataset.o; if (k) e.target.open ? openOut.add(k) : openOut.delete(k); }, true);
$("replay").addEventListener("click", () => {
  if (replay) { stopReplay(); viewPinned = false; renderCase(); return; }
  if (!detail) return;
  replay = { i: 0, timer: null }; viewPinned = false; stepReplay();
});
$("stop")?.addEventListener("click", async () => {
  $("stop").disabled = true;
  $("action-error").hidden = true;
  try { await getJSON("/api/kill", { method: "POST" }); } catch (err) { $("action-error").hidden = false; $("action-error").textContent = "Could not stop: " + err.message; $("stop").disabled = false; }
  tick();
});
$("banner").addEventListener("click", async e => {
  const btn = e.target.closest("#resume"); if (!btn) return;
  btn.disabled = true;
  $("action-error").hidden = true;
  try { await getJSON("/api/resume", { method: "POST" }); } catch (err) { $("action-error").hidden = false; $("action-error").textContent = "Could not resume: " + err.message;  btn.disabled = false; }
  tick();
});
/* Published evidence: check exact record bytes against the recorded or bookmarked head. */
const PROOF_SHA = /^[a-f0-9]{64}$/;
const sha256 = async s => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map(b => b.toString(16).padStart(2, "0")).join("");
let proofScope = null;

function proofStatus(text, state = "") {
  const result = $("trace-result");
  result.textContent = text;
  result.dataset.state = state;
}

function renderTraceProof() {
  const panel = $("trace-proof");
  panel.hidden = !STATIC || !detail?.chain || !!replay;
  if (panel.hidden && (!detail || !STATIC)) {
    proofScope?.request?.abort();
    proofScope = null;
  }
  if (panel.hidden) return;
  const id = detail.summary.id, chain = detail.chain;
  const params = new URLSearchParams(location.hash.slice(1));
  const pinned = params.get("run") === id ? params.get("sha256") : null;
  const expected = pinned ?? chain.head;
  if (proofScope?.id === id && proofScope.expected === expected && proofScope.pinned === pinned) return;
  proofScope?.request?.abort();
  const url = `data/traces/${encodeURIComponent(id)}.jsonl`;
  const valid = typeof expected === "string" && PROOF_SHA.test(expected);
  proofScope = {id, expected, pinned, url, records: chain.records, valid};
  $("trace-download").href = url;
  $("trace-hash").textContent = valid ? expected : "Unavailable";
  $("trace-command").textContent = valid ? `python -m prowl audit trace.jsonl --expect-head ${expected}` : "Reference hash unavailable";
  $("trace-reference-note").textContent = pinned === null
    ? "Reference supplied by this published walkthrough." : "Reference supplied by the SHA-256 pin in this link.";
  const pin = $("trace-permalink");
  pin.hidden = !valid;
  if (valid) pin.href = `#${new URLSearchParams({run: id, sha256: expected})}`;
  panel.querySelectorAll("button[data-proof]").forEach(button => { button.disabled = !valid; button.removeAttribute("aria-disabled"); });
  proofStatus(valid ? "Choose a check to verify this receipt." : "A valid SHA-256 reference is required.", valid ? "" : "failed");
}

async function verifyTraceProof(lines, {id, expected, records}) {
  if (lines.length !== records)
    return {ok: false, text: `Record count mismatch. Found ${lines.length} records, expected ${records}.`};
  let prev = await sha256("prowl-trace:" + id);
  const legacy = await sha256("nightshift-trace:" + id);  // trails written before the rename
  for (let i = 0; i < lines.length; i++) {
    let record;
    try { record = JSON.parse(lines[i]); } catch { return {ok: false, text: `Invalid JSON at record ${i + 1}.`}; }
    if (record?.run !== id || (record.prev !== prev && !(i === 0 && record.prev === legacy)))
      return {ok: false, text: `Hash chain broke at record ${i + 1}.`};
    prev = await sha256(lines[i]);
  }
  if (prev !== expected) return {ok: false, text: "Final hash differs from the reference hash."};
  return {ok: true, text: `All ${lines.length} records and the final hash match the reference.`};
}

$("trace-proof").addEventListener("click", async e => {
  const button = e.target.closest("button[data-proof]"), scope = proofScope;
  if (!button || !scope?.valid || scope.request) return;
  scope.request = new AbortController();
  const buttons = $("trace-proof").querySelectorAll("button[data-proof]");
  buttons.forEach(b => b.setAttribute("aria-disabled", "true"));
  proofStatus("Checking the receipt…");
  try {
    const response = await fetch(scope.url, {signal: scope.request.signal});
    if (!response.ok) throw new Error(`Download returned HTTP ${response.status}.`);
    const original = (await response.text()).split("\n").map(line => line.replace(/\r$/, "")).filter(line => line.trim());
    const verified = await verifyTraceProof(original, scope);
    if (proofScope !== scope) return;
    if (!verified.ok || button.dataset.proof === "original") {
      proofStatus(verified.text, verified.ok ? "ok" : "failed");
      return;
    }
    const altered = button.dataset.proof === "altered";
    const copy = altered ? [original[0] + " ", ...original.slice(1)] : original.slice(0, -1);
    const experiment = await verifyTraceProof(copy, scope);
    if (proofScope !== scope) return;
    const label = altered ? "Edited copy" : "Truncated copy";
    proofStatus(experiment.ok ? `${label} unexpectedly passed verification.` : `${label} rejected. ${experiment.text}`,
      experiment.ok ? "failed" : "ok");
  } catch (error) {
    if (proofScope === scope) proofStatus(`Could not verify this receipt. ${error.message} Try again.`, "failed");
  } finally {
    if (proofScope === scope) buttons.forEach(b => b.removeAttribute("aria-disabled"));
    scope.request = null;
  }
});
$("safety").addEventListener("click", e => {
  if (!e.target.closest("[data-trace-jump]")) return;
  e.preventDefault();
  $("trace-proof").querySelector("button:not(:disabled)")?.focus();
});
window.addEventListener("hashchange", () => { if (STATIC) renderTraceProof(); });

// a case can be linked to, and #run=<id>&replay=1 opens straight into its replay
const hash = new URLSearchParams(location.hash.slice(1));
if (hash.get("run")) { selected = hash.get("run"); pinned = true; }
if (STATIC) {
  if ($("stop")) document.querySelector(".bar nav").hidden = true;
  document.querySelector(".watch").hidden = true;
  $("intro").innerHTML = 'Explore a recorded run, inspect the evidence, or replay each decision. <a href="https://github.com/TushxrTxndon/prOwl">View source ↗</a> <a id="stop-evidence" href="../kill-receipt.json">Stop receipt ↗</a>';
}
tick().then(() => { if (hash.get("replay") === "1" && detail && detail.summary.state !== "running") $("replay").click(); });

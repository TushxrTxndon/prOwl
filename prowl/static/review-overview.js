"use strict";

function verificationLabel(record, isPullRequest) {
  if (record.passed == null) return "Re-test stopped. Run it again before merging.";
  if (!record.passed) return "Independent re-test failed. Do not merge.";
  if (!isPullRequest) return "Independent re-test passed.";
  const inherited = record.output?.match(/\[verification: no new failures; the same (\d+) test\(s\) fail on the PR's own commit\]/)?.[1];
  return inherited ? `Fixup introduced no new failures. ${inherited} existing failures remain.` :
    "Fixup passed independent verification against the PR head.";
}

function reviewReceipt(actions) {
  const reviews = actions.filter(a => a.path?.endsWith("/reviews") || a.url?.includes("#pullrequestreview-"));
  const entry = reviews.find(a => a.status === "done") || reviews.at(-1);
  if (entry?.status === "done") {
    const mode = entry.review_state === "COMMENTED" || entry.note?.includes("posted as a comment")
      ? "Posted as a GitHub comment" : entry.review_state === "CHANGES_REQUESTED"
        ? "Posted as a GitHub change request" : "Review published on GitHub";
    const detached = entry.note?.includes("moved stale line comments");
    return mode + (detached ? ". Line findings were moved into the review body." : ".");
  }
  const pending = entry?.status ? entry : actions.find(a => a.status && a.status !== "done");
  if (pending?.delivery === "unknown" || pending?.delivery === "sending") return "GitHub delivery unconfirmed. Check the remote result before retrying.";
  if (pending?.status?.startsWith("skipped:")) return `Publication skipped. ${pending.status.slice("skipped: ".length)}.`;
  if (pending?.status === "dry-run") return pending.note || "Review staged. GitHub publication is pending.";
  if (pending?.status) return "Review publication stopped or failed. See the run result.";
  return "No GitHub review recorded for this run.";
}

function reviewOverviewHtml(detail) {
  const overview = detail.review_overview;
  if (!overview) return "";
  const { findings, evidence } = overview;
  const rank = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
  const ordered = [...findings].sort((a,b) => (rank[a.severity] ?? 5) - (rank[b.severity] ?? 5));
  const verdict = !overview.completed ? "Review incomplete" : detail.summary.checks_only ? "Checks-only preview" : overview.verdict === "request_changes" ? "Changes recommended" :
    findings.length ? "Review findings" : "No findings reported";
  const notes = ordered.map(f => {
    const text = f.body.trim();
    const [intro, ...rest] = text.split("\n");
    const detailLine = rest.find(line => /^[-*] /.test(line));
    const preview = detailLine ? detailLine.slice(2, 222) : intro.slice(0, 200);
    return `<article class="review-finding">
      <div class="review-location"><span class="severity" data-severity="${esc(f.severity)}">${esc(f.severity)}</span>
        <code>${esc(f.path)}:${esc(f.line)}</code>${f.side === "LEFT" ? "<span>Removed line</span>" : ""}</div>
      ${md(preview)}
      ${typeof f.source_line === "string" ? `<pre><code>${esc(f.source_line)}</code></pre>` : ""}
      ${text !== preview ? `<details><summary>Read finding</summary><div class="md">${md(f.body)}</div></details>` : ""}
    </article>`;
  });
  const test = (side, name) => {
    const ref = overview[side];
    if (typeof ref === "string" && /^[0-9a-f]{40}$/i.test(ref)) name += ` ${ref.slice(0, 7)}`;
    const result = evidence.tests?.[side];
    if (!result) return `${name} · No result recorded`;
    const [code, count] = result;
    const status = code === 0 ? "Passed" : code === 1 ? "Failed" : code === 5 ? "No tests collected" : "Unavailable";
    const failures = evidence.failure_counts?.[side];
    return `${name} · ${failures > 0 ? failures + " failed" : status}${count == null ? "" : ` · ${count} tests`}`;
  };
  const states = { full: "Full patch opened", partial: "Partial patch opened", unopened: "Per-file patch unopened", omitted: "Omitted" };
  const coverage = evidence.coverage?.length ? `<details><summary>Inspect file coverage</summary><ul>${
    evidence.coverage.map(row => `<li><code>${esc(row.path || "Protected path")}</code> · ${esc(states[row.status])}${
      row.reason ? ` (${esc(row.reason)})` : ""}</li>`).join("")}</ul></details>` : "";
  const checks = detail.records.find(r => r.kind === "independent_verification");
  return `<section class="review-overview" aria-label="Review overview">
     <h3>${verdict}<span>${findings.length ? `${findings.length} finding${findings.length === 1 ? "" : "s"}` : ""}</span></h3>
     ${notes[0] || ""}
     ${notes.length > 1 ? `<details><summary>Show ${notes.length - 1} more finding${notes.length === 2 ? "" : "s"}</summary>${notes.slice(1).join("")}</details>` : ""}
     <div class="review-evidence">
       <div><h4>Test comparison</h4><p>${esc(test("base", "Base"))}</p><p>${esc(test("head", "PR head"))}</p>
       <strong>${evidence.new_failures == null ? "Comparison unavailable" : `${esc(evidence.new_failures)} new failure IDs`}</strong></div>
       <div><h4>Review coverage</h4><p>${evidence.files_changed == null ? "File coverage unavailable" :
         `${esc(evidence.patches_opened)} of ${esc(evidence.files_changed)} per-file patches opened`}</p>
       ${coverage}</div>
       <div><h4>GitHub delivery</h4><p>${esc(detail.summary.preview ? "Local preview" : reviewReceipt(detail.github_actions || []))}</p>
        ${checks ? `<p>${esc(verificationLabel(checks, true))}</p>` : ""}</div>
     </div>
   </section>`;
}

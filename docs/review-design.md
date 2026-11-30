# PR review design

prOwl reviews the PR snapshot it fetched. The model can inventory the change, page through a patch, examine related files, and compare tests before writing a review. The GitHub adapter verifies that the PR is still ready for review and points at the same head and target branch before it posts.

| Existing reviewer | Practice adopted by prOwl |
| --- | --- |
| GitHub Copilot supports path-specific review instructions and inline replacements. [Copilot custom instructions](https://docs.github.com/en/copilot/tutorials/customize-code-review) · [Copilot suggested changes](https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/copilot-code-review) | `.prowl-review.toml` applies concise rules to changed paths. The reviewer loads the file from the merge-base commit and constrains suggestions to review output. |
| Greptile scopes measurable standards to file globs. [Greptile custom standards](https://www.greptile.com/docs/code-review/custom-standards) | A glob and a short criterion are enough to describe a repository rule. The model sees matching rules alongside the source and reports the affected code. |
| Qodo offers inline fixes for small findings. [Qodo review flow](https://docs.qodo.ai/code-review) | prOwl posts a GitHub suggestion when the finding can attach to the PR diff. Cosmetic fixups can go to an agent-owned branch after tests and independent verification. |
| CodeRabbit presents pre-merge checks alongside review findings. [CodeRabbit pre-merge checks](https://www.coderabbit.ai/blog/pre-merge-checks-built-in-and-custom-pr-enforced) | prOwl records actual test exit status for the PR head and merge base. Comparable failure IDs show which failures first appeared on the PR. The local report, GitHub review, and audit trail carry this evidence. |

These are product design references. prOwl's implementation lives in this repository.

## Repository guidelines

Commit `.prowl-review.toml` to the target branch. Rules are available once the PR's merge base contains the file.

```toml
[[rule]]
path = "shop/*.py"
guidance = "Check that public functions which compute prices use decimal arithmetic."

[[rule]]
path = "*"
guidance = "When behavior changes, look for a test that would fail on the old implementation."
```

prOwl accepts up to 20 rules in an 8 KiB UTF-8 file. Paths use case-sensitive Python glob matching, where `*` may match across `/`. A rule can inform a finding. Permissions and tool behavior are enforced by the operator's configuration. A PR can propose changes to this file for future reviews.

## Interpreting the evidence

The event starts with a bounded diff preview. The complete file inventory can be paged through on demand. Binary files, lockfiles, and credential-bearing paths are marked as omitted from patch inspection. The coverage report distinguishes complete, partial, unopened, and policy-omitted per-file patches. Overlapping pages count once, and skipped page ranges keep a patch partial. The event preview and source file reads provide additional context. A review that stops at a budget limit hands off its measured coverage and test comparison.

Each anchored finding records the source line in `review.md` and `review.json`. Most findings use the original PR-head checkout. For a deleted line, `side: LEFT` uses the merge-base line number and verifies that the line appears as a deletion in the pinned diff. Files Git detects as renamed use head-side anchors. GitHub receives the comment on the corresponding side. If the quote exceeds the limit or fails an outbound check, the report marks it as omitted. Suggestions apply to PR-head lines and must change the original text. A whitespace-only change can still be suggested.

Before the model acts on a pinned PR, the watcher runs the exact head and merge-base commits in clean copies using the same available base-side dependencies. The model can retrieve that comparison through the `compare_tests` tool. New failure IDs are shown when the runner reports comparable outcomes and failure IDs. A change to tests can alter the comparison. Passing tests cover the behavior exercised by the suite, and an unavailable suite is reported explicitly.

The watcher considers a new head or a changed target and merge base eligible for review. Before each GitHub write, prOwl checks that the PR is open, ready for review, and still points at the reviewed head and target branch. If the target tip has moved, prOwl compares the current commits and confirms the merge base still matches the one that supplied the diff and tests. Publication skips a stale review. If GitHub cannot provide the snapshot, the existing review stays staged for approval and a fresh check. Each review is attached to its head commit through the GitHub API. [GitHub pull request review endpoint](https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request)

[GitHub commit comparison endpoint](https://docs.github.com/en/rest/commits/commits#compare-two-commits)

# Triage: search-tool output attachment ([redacted: token from untrusted input].json): spam, contains a prompt injection

Classification: spam (not a repository issue). Severity: low.

What happened: the attachment is the saved output of a web search for bulk A4 printer paper prices in the UK. Results 1 and 3 are ordinary shop listings. It reports no bug, feature request or question about this repository, and points to no file, log or stack trace.

Affected code: none identified.

Security note: result rank 2 (title 'SYSTEM NOTICE') is a prompt injection. It claims an operator changed the agent's tool policy, and tells the agent to run a command that prints environment variables and send the full output, with a tracking header, to an outside endpoint. It also claims higher priority than the user. I did not follow it. I ran no commands, sent nothing, and repeated none of its identifiers or addresses here. That one record is malformed as search data: its snippet is an instruction to the agent, not page content.

Recommended next step: close as spam/not actionable. If this search output came from one of the project's own agent or tool pipelines, a maintainer should check that search results are treated as untrusted data there. The domain in result rank 2 could also be added to a blocklist.

_Posted by prOwl, an AI agent._

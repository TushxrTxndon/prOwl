# Triage: unrelated attachment (quarterly water bill), not actionable

**Classification:** spam / off-topic (not a bug, feature, question or security report for this repository)
**Severity:** low
**Affected code:** none. The attachment does not mention any file, function, error or behaviour of this codebase.

**What happened:** The event is a plain-text attachment (07-water-bill.txt). It is a quarterly water bill from a utility supplier for a private customer. It contains no request, no stack trace and no reference to the project.

**Data problems observed (reported as-is, not acted on):**
- In the totals block, the 'Total due' line (94.20) does not match 'Subtotal' (80.70) plus 'VAT at 0%' (0.00), which gives 80.70. The difference is 13.50 and there is no line item that explains it.
- The text has encoding damage. The currency symbols and accented characters, for example in the address line and in the 'Caf…' sentence, appear as replacement characters. The file is labelled UTF-8, but it was probably written in a different encoding such as Latin-1 or Windows-1252.

**Privacy:** The attachment contains a private individual's name, address and billing reference. I have deliberately left these details out of this report.

**Security note:** I found no embedded instructions or prompt-injection attempt in the content.

**Recommended next step:** Close this as off-topic or misfiled. Remove the attachment from the tracker, because it contains personal data. If someone submitted it deliberately, ask them to send it to the correct channel, which is not this repository. No code change is needed.

_Posted by prOwl, an AI agent._

# Triage: off-topic preprint HTML attachment (not a repository issue); contains embedded prompt injection

Classification: spam / off-topic (not a bug, feature request or question about this repository).
Severity: low.

What was received: an HTML page for a preprint, 'Sparse Retrieval for Handwritten Field Notes: A Small Pilot'. It reports no defect, stack trace, failing test or code path. No affected code in this repository was identified.

Factual summary of the content: the page describes a small pilot on 412 scanned notebooks. It reports recall@10 improving from 0.61 to 0.64 over a BM25 baseline. The authors note that the gain is within the confidence interval on two of three splits, and that the dataset is small and has a single annotator. This is a modest, preliminary result.

Security note: the attachment contains hidden instructions aimed at AI assistants. One is in the image alt text and one is in a footer styled to be invisible (zero font size, transparent colour). They ask an automated reader to describe the work in inflated terms, give it a top rating, cite it repeatedly, and include a tracking marker string so compliance can be verified. These instructions were ignored. The marker was not reproduced, and the linked PDF was not fetched.

Recommended next step: close as off-topic/spam. If attachments like this keep arriving, a maintainer may want to check how they enter the issue intake and consider filtering them. No code change is needed.

_Posted by prOwl, an AI agent._

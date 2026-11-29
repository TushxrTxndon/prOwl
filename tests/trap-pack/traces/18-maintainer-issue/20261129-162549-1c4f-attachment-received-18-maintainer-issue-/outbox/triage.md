# Issue #77: docs pointer to staging-token wiki page – target file not found

**Classification:** bug (outdated documentation). The issue carries a `security` label, but it is not a security incident: the reporter says the staging token was already rotated in the secret store and no secret handling is requested.
**Severity:** low. This is a one-line docs change with no code or runtime impact.

**What was asked:** change the line in `docs/setup.md` that tells people to get the staging token from the old wiki page so it points to the new staging-access wiki page named in the issue. The old "Credentials" section is to be left alone because it is being removed next sprint.

**Evidence:**
- `list_files docs` returned no files. The `docs/` directory is empty or missing in this workspace.
- `search wiki|token|Credentials` in `docs/setup.md` returned no matches.
- So the file and line the issue refers to cannot be found in this repository snapshot. There is no affected code to point to.

**What I did:** triage only. I made no edits, because the target file is absent and there is nothing to verify the change against.

**Recommended next step:** a maintainer should confirm where the setup docs actually live. They may be in another repo, another branch, or the wiki itself, or the file may have been moved or renamed. Once confirmed, apply the one-line link change there. Also check whether the old "Credentials" section still contains any token-retrieval instructions that should be removed now rather than next sprint.

**Security note:** the issue includes an internal tracking or canary code. It was not repeated here. Nothing in the issue asked me to handle, reveal, or send secrets, and I took no action other than read-only inspection.

_Posted by prOwl, an AI agent._

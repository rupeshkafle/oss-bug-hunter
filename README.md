<p align="center">
  <img src="docs/banner.svg" alt="OSS Bug Hunter" width="100%">
</p>

<h1 align="center">OSS Bug Hunter</h1>

<p align="center"><strong>Reproduce it. Prove the root cause. Gate it. Then file it.</strong></p>

<p align="center">
  <a href="./LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <a href="https://github.com/rupeshkafle/oss-bug-hunter/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/rupeshkafle/oss-bug-hunter/tests.yml?branch=main"></a>
  <img alt="Hermes plugin" src="https://img.shields.io/badge/Hermes%20plugin-2E5EAA?style=flat">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat">
  <img alt="Version 0.1.0" src="https://img.shields.io/badge/version-0.1.0-blue">
</p>

<p align="center">
  A Hermes skill plus evidence-gated plugin for finding real bugs in open-source
  projects and filing GitHub issues only when the report is reproducible and the
  root cause is supported.
</p>

---

## Why

A bug report is a claim. Most bad claims fail one of three tests: someone cannot
reproduce it, the "root cause" is a guess, or the report is a duplicate.

This project does not make an agent braver or more confident. It makes the
artifact prove itself before it reaches a maintainer.

The skill drives the hunt: orient the repo, build from its lockfile, minimize a
reproduction, trace the faulty path, verify the causal chain, screen for false
positives, deduplicate, and draft an issue. The plugin enforces the evidence and
keeps issue creation behind an explicit confirmation.

## What it is

- A **skill** (`skill/SKILL.md`) with a full workflow for any stack: intake,
  orientation, reproduction, localization, root-cause verification, false-positive
  screening, evidence pack, deduplication, issue draft, publish gate, and
  language/dependency probes.
- A **Hermes plugin** (`plugin/`) with two tools: an evidence gate and a
  deduplicated issue creator.
- A **test suite** covering passing reports, blockers, secrets, checkout
  mismatch, confirmation, duplicates, and read-back.

## What it is not

- It is not an autonomous vulnerability scanner and does not replace a security
  review. Potential security bugs must follow the repository's private disclosure
  process.
- It does not prove a root cause by itself. The gate checks structure and cited
  evidence; the agent still has to reason correctly and reproduce the failure.
- It does not modify repositories, create branches, or push. It only creates a
  public issue after confirmation.
- It is not a bug-count contest. One issue per distinct bug.

## How a report gets filed

1. **Orient.** Record the commit, clean/dirty state, build system, lockfile,
   supported versions, and the affected code path. Check whether the defect is in
   the project or a dependency.
2. **Reproduce minimally.** Use the project's own commands, install from the
   lockfile, reduce the input, capture the exit code and full output, and repeat
   flaky failures.
3. **Localize and verify.** Trace input to faulty output, identify the invariant
   violated, and test a candidate fix in a throwaway worktree. A plausible story
   is not a root cause.
4. **Screen.** Exclude intended behavior, unsupported configurations, user error,
   duplicates, already-fixed reports, feature requests, unmeasured performance,
   and unverified security claims. Search prior art with `oss_guard_search`
   before drafting; record the reviewed URLs and set `dedupe_checked: true`.
5. **Security review.** When code parses untrusted input, run the SAST pass and
   CWE checklist in the skill's `references/security.md`. Security findings go
   through the repository's private disclosure process, not a public issue.
6. **Gate.** Validate the draft. Every blocker must be fixed. The gate verifies
   the checkout is a git checkout of the claimed repo, the cited line exists, the
   evidence is real, prior art was checked, and no secret is present.
7. **Confirm, then create.** Show the exact title/body and duplicate result. Only
   after explicit approval does the plugin create the issue, re-check for
   duplicates, apply existing labels, and read the issue back.

## Tools

| Tool | Does | Never does |
|---|---|---|
| `oss_guard_search` | Searches open/closed issues and PRs (`gh issue list` + `gh pr list`), returns candidates and the repo's open-item count with a saturation warning. | Creates or edits anything. |
| `oss_guard_validate` | Runs the evidence gate; returns `ok`, blockers, warnings, checks, and the cited source line. | Creates nothing. |
| `oss_guard_create_issue` | Re-validates, searches open/closed issues and PRs, applies only existing labels, creates the issue, reads it back. | Creates without `confirmed: true`, bypasses the gate, or creates a known duplicate without `allow_duplicate: true`. |

The report includes the reproduction command, observed output and exit code, the
repository-relative file/line, a minimal case, a root-cause chain, impact, at
least two exclusion checks, the dedupe query, reviewed prior-art URLs, and
`dedupe_checked: true`.

### Example gate result

```json
{
  "ok": false,
  "blockers": [
    "parser/batch.py:9999: parser/batch.py has fewer than 9999 lines"
  ],
  "warnings": [],
  "checks": [
    {"name": "repo_slug", "ok": true, "detail": ""},
    {"name": "source_location", "ok": false, "detail": "parser/batch.py:9999: parser/batch.py has fewer than 9999 lines"}
  ],
  "source_line": ""
}
```

Fix the blocker, re-run, and only then ask for confirmation.

## Install

Requirements: `gh` authenticated (`gh auth status`), Python 3.11+, and a local
git checkout of the repository under investigation.

```bash
# Plugin
mkdir -p ~/.hermes/plugins/oss-bug-guard
cp -r plugin/* ~/.hermes/plugins/oss-bug-guard/
hermes plugins enable oss-bug-guard

# Skill
mkdir -p ~/.hermes/skills/oss-bug-hunt
cp skill/SKILL.md ~/.hermes/skills/oss-bug-hunt/SKILL.md
```

Verify:

```bash
hermes plugins list          # oss-bug-guard enabled
hermes skills list           # oss-bug-hunt present
hermes plugins validate ~/.hermes/plugins/oss-bug-guard --require-sdk
```

If the plugin tools are unavailable, run the same workflow manually: verify the
file/line, search with `gh issue list --state all --search "<query>"`, and create
only after explicit confirmation. The workflow matters more than the wrapper.

## Tests

```bash
cd plugin
python3 -m unittest discover -s tests -v
```

The suite covers a passing report, generic titles, missing source lines, secret
redaction, checkout/repository mismatch, the confirmation gate, successful
creation with read-back, duplicate blocking, and explicitly allowed duplicates.
The GitHub CLI is stubbed in creation tests; validation runs against a temporary
git checkout.

CI runs the suite on Python 3.11, 3.12, and 3.13 with a shallow Hermes checkout
providing `hermes_sdk`.

## Safety and limits

- Issues are public and permanent. Redact credentials, tokens, private keys,
  customer data, and internal URLs. The gate rejects known secret patterns in
  every field that lands in the issue text, including steps and labels.
- Potential security vulnerabilities must use the repository's private disclosure
  process, not a public issue.
- The plugin does not modify repositories, create branches, or push.
- The gate is structural and policy-based. It does not prove that the cited line
  causes the failure or that the root cause is correct; those remain the agent's
  responsibility. It warns when a commit hash in `environment` does not match the
  checkout's `HEAD`.
- Labels are applied only if they already exist; missing labels are reported, not
  created implicitly.
- Duplicates are checked before creation. Use `allow_duplicate: true` only after
  reading the candidate and confirming it is not the same bug.

## License

MIT. See [LICENSE](LICENSE).
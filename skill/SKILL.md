---
name: oss-bug-hunt
description: "Hunt real bugs in open-source repositories and file a GitHub issue only with reproducible evidence. Use when asked to find, diagnose, or verify a bug in a project, triage a crash or wrong result, or prepare an upstream issue. Requires root cause, a minimal reproduction, false-positive screening, deduplication, and an explicit publish gate."
metadata:
  hermes:
    tags: [debugging, oss, github, issue, root-cause]
    category: software-development
---

# OSS bug hunt → GitHub issue

Goal: a maintainer can reproduce the bug from the issue and understand why it happens. A suspicious line is not a bug. A plausible story is not a root cause. No issue without a reproduction and a verified cause.

## 0. Hard rules

1. No reproduction, no issue. If you cannot reproduce it, report what you tried and stop. Do not file a "might be a bug". A stubbed test, fixture, or green suite for the hunting tool is not validation of a bug; the claim needs a real checkout, a real command, and real output.
2. A bug is a real deviation from intended behavior on a supported version, configuration, or platform. Intended behavior, unsupported configurations, and user errors are not bugs.
3. Every issue needs: exact command(s), exit status, full relevant output, commit/tag, runtime and dependency versions, a minimal case, and the file/line of the cause.
4. Root cause means a causal chain you tested: input → code path → violated invariant or assumption → observable result. A guess, a blame line, or a stack-trace frame is not enough. A passing evidence gate is necessary, not sufficient: it checks structure and cited evidence, not causality. Verify the cause independently.
5. Screen for duplicates before creating. Check open and closed issues and pull requests. If a duplicate exists, link it or comment; do not pile on.
6. Public issues are permanent. Redact credentials, tokens, private keys, customer data, and internal URLs. If the report may be a security vulnerability, stop and follow the repository's SECURITY.md / private advisory process. Never post exploit details publicly.
7. Publish only after the user explicitly confirms the exact draft. Never create an issue in a repository you have not been asked to affect, and never create one on the user's behalf without that confirmation.
8. One issue per distinct bug. If two symptoms share one root cause, file one issue. Do not file follow-ups for the same cause.
9. Do not modify the upstream repository. Use a throwaway worktree or branch for experiments; do not commit or push without a separate explicit request.
10. If the defect is in a dependency rather than the consumer project, file it upstream (or link the upstream report) unless the consumer's configuration or code is the cause. Prove the boundary before choosing the repository.

## 1. Intake

Gather, in one batch if possible:

- repository URL or local path, and the branch/tag/commit to test;
- the symptom: what happens, what should happen, and how often;
- environment: OS, runtime/language version, architecture, relevant config, dependencies;
- what the user already tried, and any logs or stack traces.

If a required fact is missing, ask once and stop. Do not invent a version, a reproduction, or an expected behavior. If the user gives only a URL, clone it and determine the rest from the repository.

## 2. Orient before changing anything

1. Record the exact revision: `git rev-parse HEAD`, `git status --porcelain`, `git remote -v`. Note if the tree is dirty.
2. Read the README, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, and any issue/PR templates. Learn build, test, and support-policy expectations.
3. Identify the build system and dependency manager: `pyproject.toml`/`setup.py`/`uv.lock`/`requirements.txt`, `package.json`/`package-lock.json`/`pnpm-lock.yaml`/`yarn.lock`, `go.mod`/`go.sum`, `Cargo.toml`/`Cargo.lock`, `pom.xml`/`build.gradle*`, `Gemfile`/`Gemfile.lock`, `composer.json`/`composer.lock`, `CMakeLists.txt`/`Makefile`.
4. Find the entry point, the public API, and the tests that cover the affected area. Run the relevant test suite before changing anything to get a baseline.
5. Check supported versions/platforms and whether the reported version is still supported. A bug only on an EOL runtime may still matter for users, but say so explicitly.
6. Build a mental dependency map: direct dependencies, locked/transitive versions, optional features, platform gates, and whether the faulty code path is even enabled by default. Do not assume the bug is in the project's own code.

## 3. Reproduce minimally

Before the reproduction steps, run the project's smallest startup/import path and instantiate its native dependencies in memory. A missing native binding, blocked install script, or ABI mismatch is an environment problem, not the app bug; fix or isolate it and record the runtime you actually used.

1. Use the project's own documented build/test commands. Install from the lockfile when one exists; record resolved versions when it does not.
2. Use a clean environment when practical (fresh venv/container, clean `node_modules` via the package manager's frozen install). If the bug only appears in your current environment, say that and isolate it.
3. Reduce the input until the failure still occurs. Keep the reduction honest: do not delete checks that change the behavior. Record the minimal command, input, and any files.
4. Capture the full stdout/stderr, the exit code, and the working directory. Truncate only long logs, and say what was truncated. Never hide the failing lines.
5. Run the reproduction on the current default branch at the recorded commit. If the user reported an older release, test that release too and note whether it is fixed.
6. For flaky failures, repeat at least three times and record the pattern. A single intermittent run is not enough for a high-confidence issue.
7. If the failure requires credentials, private data, or hardware you do not have, do not fabricate it. Report that reproduction is blocked and what is needed.

## 4. Localize and establish root cause

1. Trace from the input to the faulty output: call path, data transformations, and the first point where reality diverges from intent.
2. Read the surrounding tests and documentation for the intended contract. A test that asserts the current behavior may encode the bug; distinguish that from a specification.
3. Use the stack trace, debugger, logging, or targeted instrumentation. Identify the exact file and line where the invalid state is created or consumed.
4. Check recent history: `git log --oneline`, `git blame`, `git log -S"<symbol>"`. A recent change is a lead, not proof. Check whether the behavior was intentional and documented.
5. State the invariant or assumption that is violated, and why the code violates it. Example form: "X assumes Y; Z can produce not-Y, and the next step does not re-check it."
6. Verify with a targeted experiment: add a temporary assertion, run a minimal test, or apply a candidate fix in a throwaway worktree. If the candidate fix makes the reproduction pass and targeted tests pass, the root cause is strongly supported. If it does not, revise the cause.
7. Check scope: does the bug affect only the reported input, a class of inputs, or the default path? Note platform/version/feature-flag conditions. Overstating scope is a false positive. Test benign variations of the condition (query string, trailing slash, alternate supported version, locale/timezone); exact string/path comparisons are a common source of both real bugs and false positives.
8. If the defect is in a dependency, confirm the boundary: the consumer passes valid input, the dependency's contract is violated, and the consumer does not configure around it. Then report upstream with a link to the consumer issue only if it adds context.

A candidate fix is optional. If you include one, label it as suggested and say whether you tested it. Do not present an untested patch as the solution.

## 5. False-positive screen (answer every item)

Do not file if any answer is "yes" and explains the observation as intended or environmental:

- The behavior is documented, specified, or asserted by the project's own tests as intended.
- The user is on an unsupported version, platform, configuration, or feature combination.
- The input is invalid, out of contract, or the result is correct for that input.
- It is a duplicate of an open or closed issue/pull request.
- It is already fixed in the tested commit or a newer release.
- It is a feature request, refactor, performance claim without measurement, or style/naming preference.
- It is a security report without a valid impact statement; follow private disclosure instead.
- It is flaky/environment-specific and you cannot isolate a deterministic cause.
- It is a dependency bug and the consumer does not cause it.

If a screen is ambiguous, gather one more piece of evidence. If it remains ambiguous, do not file; report the ambiguity to the user.

## 6. Evidence pack

Include only what a maintainer needs:

- Checkout: the local path is a git checkout of the reported repo; the gate
  verifies its `origin` remote matches `OWNER/NAME`.
- Title: specific, component-oriented, and reproducible. Avoid "Bug", "Crash", "Issue", or a bare stack trace.
- Environment: OS, architecture, runtime/version, dependency versions (from the lockfile or resolved output), commit/tag, and relevant config/feature flags.
- Steps: numbered, exact, minimal, and runnable by someone else.
- Expected vs actual: concrete and observable.
- Evidence: command(s), exit codes, full relevant output, and the file:line of the cause.
- Root cause: the causal chain, the invariant violated, and the evidence that rules out alternatives.
- Impact: who is affected, how badly, and under what conditions. Do not inflate severity.
- Workaround: if known and verified, or "none known".
- Checks performed: what you ruled out (versions, configurations, duplicates, related tests). This is what distinguishes a real report from a guess.
- Redaction: remove secrets and personal data before anything is written. When reviewing a file that contains a secret-shaped fixture, `read_file` masks the literal as `[REDACTED …]` in its output while the file on disk keeps it — confirm with a grep/exit-code check, not the displayed text.

Do not include unrelated logs, entire dumps, or speculation. Do not say "obviously", "clearly", or "this must be". State what you observed and what you concluded.

## 7. Deduplicate

Search the target repository and, if relevant, the dependency:

- `gh issue list --repo OWNER/NAME --state all --search "<exact error string>" --limit 30`
- `gh issue list --repo OWNER/NAME --state all --search "<symptom>" --limit 30`
- `gh pr list --repo OWNER/NAME --state all --search "<symptom>" --limit 30`
- Search for the exact error text, the minimal input, the file/function names, and the version.

Read the full issue/PR, including comments and linked commits, before deciding. A closed issue that was fixed, declined, or duplicates another issue changes the action. If a close match exists but the report differs materially (new version, new root cause, new platform), say so explicitly; do not file a near-copy. Record the queries and results in your working notes.

## 8. Draft the issue

Use this shape, adapted to the repository's template if one exists:

```markdown
Title: <component>: <observable symptom> when <condition>

## Summary
What is wrong and who is affected.

## Environment
- OS/arch:
- Runtime/version:
- Commit/tag:
- Dependencies/features/config:

## Steps to reproduce
1.
2.

## Expected
...

## Actual
...

## Evidence
Command:
```bash
...
```
Exit code: N

Output:
```
...
```

Root cause: <causal chain> (`path/to/file:line`).

Minimal reproduction:
```
...
```

## Impact
...

## Workaround
... or "None known"

## Checks performed
- ...
```

Rules:

- One clear claim per issue. Separate bugs mean separate issues.
- The reproduction must be sufficient without your local machine state.
- Include the commit and versions; maintainers need to know whether this is already fixed.
- Do not include a patch unless it is a separate, clearly labeled suggestion.
- Do not mention internal reasoning, tool names, or that an agent found it.
- Match the repo's issue template and label conventions if they exist.

## 9. Publish gate

1. Run the evidence gate tool (`oss_guard_validate`) and fix every blocker. The tool checks structure, source-line existence, secrets, and required fields; it does not replace your judgment. A green gate means the draft is complete, not that the cause is correct; keep the independent causal evidence in the report.
2. The gate's secret scan covers every field that lands in the issue text (steps, labels, component, language included). The gate does not execute your reproduction; verify the output yourself. It compares the checkout `HEAD` to any commit hash in `environment` and warns on a mismatch, so keep the reported revision equal to the checkout you tested.
3. Show the user: verdict, one-paragraph root cause, evidence summary, duplicate-check result, and the exact title/body. Ask: "Open this as a GitHub issue in OWNER/REPO?" Run the duplicate search yourself before asking (`gh issue list --state all --search` and `gh pr list --state all --search`): `oss_guard_validate` does not search, and `oss_guard_create_issue` searches issues and PRs only after confirmation.
4. Only after an explicit yes, call `oss_guard_create_issue` with `confirmed: true` in the report. If the user edits the draft, use their text. If they say no, stop.
5. If the plugin tool is unavailable, do the same checks manually: verify the file/line, search with `gh issue list --state all --search "<query>"`, create only after explicit confirmation with `gh issue create`.

## 10. Language and dependency probes

Use the project's tooling; these are starting points, not mandates.

| Stack | Build/test | What to check |
|---|---|---|
| Python | `python -m venv`, `uv sync`/`pip install -r`, `pytest -q` | Traceback frames, `sys.version`, platform, C extensions, mutable defaults, None/ints/floats, encoding, timezone, async loops, resource leaks |
| TypeScript/JavaScript | `npm ci`/`pnpm i --frozen-lockfile`, `tsc --noEmit`, test runner | Node version, tsconfig target/lib, async/promise handling, undefined/NaN, JSON dates, path separators, event loop |
| Go | `go test ./...`, `go vet`, `go test -race` | Modules/toolchain, nil interfaces, goroutine leaks, context cancellation, integer division, time/location, loop-variable capture in old versions |
| Rust | `cargo test`, `cargo clippy`, feature/MSRV checks | Ownership/borrow, `unwrap` on user input, integer overflow in release, panic vs abort, async runtime, `Send`/`Sync` |
| Java/JVM | `./gradlew test` or `mvn test` | JDK version, GC/threads, null, numeric caching, locale/date, classpath, metaspace/out-of-memory |
| C/C++ | CMake/Make, `-fsanitize=address,undefined`, valgrind | Uninitialized memory, bounds, dangling pointers, integer overflow, alignment, encoding, lifetime |
| Ruby/PHP/.NET | Bundler/composer/`dotnet test` | Lockfile/versions, null/nil, numeric types, locale/encoding, concurrency, framework lifecycle |

Dependencies: record the resolved versions and the feature/platform path that reaches the bug. Check whether the bug reproduces with the dependency at its minimum supported version and with the latest. If the dependency is the cause, report it there with the consumer's input and versions; link the consumer issue only if it clarifies the report. Do not pin-around a bug in an issue as if it were fixed.

## 11. Report back to the user

Give a short, evidence-backed verdict:

- Filed: issue URL/number, title, root cause, and the exact evidence.
- Not filed: why (not a bug, duplicate, cannot reproduce, blocked, security/private), and what would change the verdict.
- Blocked: what is missing (access, credentials, hardware, a reproducible input).

Do not claim an issue was created unless the tool's read-back confirms it.
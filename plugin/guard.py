"""Evidence gate and GitHub issue creation for the OSS bug hunter.

The gate deliberately refuses to rely on a model's self-description: every
issue must carry a command, an observed result, a source location, a minimal
case, and a root cause. Nothing here fabricates evidence; it checks what is
supplied and, for creation, asks the GitHub CLI to deduplicate and read back.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

from hermes_sdk import ToolParams
from pydantic import Field

SECRET_PATTERNS = {
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:ghp_|gho_|ghu_|ghs_|ghr_)[A-Za-z0-9]{36}\b"),
    "GitHub fine-grained token": re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "Stripe secret key": re.compile(r"\bsk_live_[0-9A-Za-z]{16,}\b"),
    "Private key block": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"
    ),
}

DEDUPE_URL_PATTERN = re.compile(
    r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:issues|pull)/\d+$"
)

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "than", "that", "this",
    "these", "those", "it", "its", "be", "is", "are", "was", "were", "to",
    "of", "in", "on", "at", "for", "with", "without", "from", "by", "as",
    "not", "no", "cannot", "can't", "doesn't", "do", "does", "done", "when",
    "where", "which", "who", "whom", "whose", "why", "how", "what", "bug",
    "issue", "crash", "error", "fail", "failure", "fails", "broken", "wrong",
    "always", "never", "still", "just", "only", "also", "into", "over", "up",
}


class Evidence(ToolParams):
    reproduction_command: str = Field(
        min_length=8,
        max_length=2000,
        description="Exact command that reproduces the failure, run from the checkout root.",
    )
    observed_output: str = Field(
        min_length=20,
        max_length=20000,
        description="Full relevant stdout/stderr from that command. Do not truncate away the failure.",
    )
    command_exit_code: int = Field(
        ge=-256,
        le=255,
        description="Process exit code from the reproduction command (0 is allowed for wrong-output bugs).",
    )
    file_path: str = Field(
        min_length=1,
        max_length=500,
        description="Repository-relative path to the file containing the cause.",
    )
    line_number: int = Field(
        ge=1,
        le=10_000_000,
        description="Line number in file_path where the cause is created or consumed.",
    )
    minimal_case: str = Field(
        min_length=20,
        max_length=4000,
        description="Smallest input, test, or snippet that still reproduces the failure.",
    )
    build_or_test_command: str = Field(
        min_length=4,
        max_length=500,
        description="Command used to build or run the relevant test/target.",
    )


class Report(ToolParams):
    repo: str = Field(
        min_length=4,
        max_length=200,
        description="GitHub repository as OWNER/NAME or a GitHub URL.",
    )
    checkout_path: str = Field(
        min_length=1,
        max_length=1000,
        description="Absolute local path to the checkout that was tested.",
    )
    title: str = Field(
        min_length=12,
        max_length=120,
        description="Specific issue title: component, symptom, and condition.",
    )
    severity: Literal["critical", "high", "medium", "low"] = Field(
        description="Impact: critical, high, medium, or low.",
    )
    component: str = Field(
        min_length=2,
        max_length=80,
        description="Affected component, module, or user-facing area.",
    )
    language: str = Field(
        min_length=2,
        max_length=40,
        description="Primary language/stack of the affected code.",
    )
    environment: str = Field(
        min_length=20,
        max_length=2000,
        description="OS, architecture, runtime/version, commit/tag, and dependency/tool versions.",
    )
    steps: list[str] = Field(
        min_length=2,
        max_length=30,
        description="Numbered reproduction steps, minimal and exact.",
    )
    expected: str = Field(
        min_length=10,
        max_length=2000,
        description="The intended observable behavior, with its source if documented.",
    )
    actual: str = Field(
        min_length=10,
        max_length=2000,
        description="The actual observable behavior, including the error or wrong value.",
    )
    root_cause: str = Field(
        min_length=40,
        max_length=4000,
        description="Causal chain: input, code path, violated invariant/assumption, observable result.",
    )
    impact: str = Field(
        min_length=20,
        max_length=2000,
        description="Who is affected, how badly, and under what conditions.",
    )
    checks_performed: list[str] = Field(
        min_length=2,
        max_length=30,
        description="Checks that ruled out alternatives: versions, configs, duplicates, related tests.",
    )
    evidence: Evidence
    dedupe_query: str = Field(
        min_length=8,
        max_length=300,
        description="Search query used to check for existing issues/PRs.",
    )
    dedupe_checked: bool = Field(
        default=False,
        description=(
            "Set true only after searching open and closed issues and pull requests "
            "for this bug (oss_guard_search or gh) and reading the matches."
        ),
    )
    dedupe_matches: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="GitHub issue/PR URLs reviewed during the prior-art check; may be empty.",
    )
    labels: list[str] = Field(
        default_factory=list,
        description="Optional repository labels to apply (max 5).",
    )
    workaround: str = Field(
        default="",
        max_length=2000,
        description="Verified workaround, or an empty string if none is known.",
    )
    confirmed: bool = Field(
        default=False,
        description="Set true only after the user has explicitly confirmed this exact draft. Default false.",
    )
    allow_duplicate: bool = Field(
        default=False,
        description="Set true only after verifying an existing issue/PR is not the same bug.",
    )


def _repo_slug(raw: str) -> str | None:
    value = raw.strip().rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    if "github.com/" in value:
        value = value.split("github.com/", 1)[1].split("?", 1)[0].split("#", 1)[0]
    elif value.startswith("git@github.com:"):
        value = value.split(":", 1)[1]
    elif value.startswith("ssh://git@github.com/"):
        value = value.split("github.com/", 1)[1]
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
        return value
    return None


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9_./-]*", text.lower())
        if len(token) > 3 and token not in STOPWORDS
    }


def _secret_hits(*texts: str) -> list[str]:
    hits: list[str] = []
    for label, pattern in SECRET_PATTERNS.items():
        if any(pattern.search(text) for text in texts if text):
            hits.append(label)
    return hits


def _checkout_matches_repo(checkout: Path, slug: str) -> tuple[bool, str]:
    git_dir = checkout / ".git"
    if not git_dir.exists():
        return False, "checkout_path is not a git checkout (missing .git)"
    try:
        completed = subprocess.run(
            ["git", "-C", str(checkout), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"cannot read git remote: {exc}"
    if completed.returncode != 0:
        return False, "checkout has no origin remote"
    remote = completed.stdout.strip()
    remote_slug = _repo_slug(remote)
    if remote_slug and remote_slug.lower() == slug.lower():
        return True, remote
    return False, f"checkout origin ({remote}) does not match repo ({slug})"


def _read_source_line(repo_root: Path, file_path: str, line_number: int) -> tuple[bool, str]:
    candidate = Path(file_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        return False, "file_path must be repository-relative and must not contain '..'"
    path = (repo_root / candidate).resolve()
    try:
        path.relative_to(repo_root.resolve())
    except ValueError:
        return False, "file_path escapes the checkout"
    if not path.is_file():
        return False, f"file not found: {file_path}"
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle, 1):
                if number == line_number:
                    raw = line.rstrip("\r\n")
                    if not raw.strip():
                        return False, f"{file_path}:{line_number} is blank"
                    return True, raw[:300]
                if number > line_number:
                    break
    except OSError as exc:
        return False, f"cannot read {file_path}: {exc}"
    return False, f"{file_path} has fewer than {line_number} lines"


def validate_report(report: Report) -> dict[str, Any]:
    blockers: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            blockers.append(detail or name)

    slug = _repo_slug(report.repo)
    check("repo_slug", slug is not None, f"repo is not an OWNER/NAME GitHub slug: {report.repo!r}")

    generic_titles = {
        "bug", "bug report", "issue", "crash", "error", "exception", "failure",
        "test", "fix", "problem", "anomaly", "incorrect behavior",
    }
    check(
        "title_specific",
        report.title.strip().lower() not in generic_titles and len(report.title.split()) >= 4,
        "title is generic or too short; name the component, symptom, and condition",
    )

    clean_steps = [step.strip() for step in report.steps if step and step.strip()]
    check(
        "steps_minimal",
        len(clean_steps) >= 2
        and all(len(step) >= 4 for step in clean_steps)
        and len({step.lower() for step in clean_steps}) == len(clean_steps),
        "provide at least two distinct, non-empty reproduction steps",
    )

    check(
        "expected_vs_actual",
        report.expected.strip().lower() != report.actual.strip().lower(),
        "expected and actual are identical",
    )

    check(
        "root_cause_substantive",
        len(report.root_cause.strip()) >= 40,
        "root_cause must state a causal mechanism, not just describe the symptom",
    )

    causal_words = ("because", "since", "caused", "assum", "invariant", "expects", "should", "therefore")
    if not any(word in report.root_cause.lower() for word in causal_words):
        warnings.append(
            "root_cause does not state an explicit causal link; make the input-to-output mechanism explicit"
        )

    check(
        "environment_specific",
        len(report.environment.strip()) >= 20
        and (
            bool(re.search(r"\b\d+\.\d+(?:\.\d+)*\b", report.environment))
            or bool(re.search(r"\b[0-9a-f]{7,40}\b", report.environment, re.IGNORECASE))
        ),
        "environment must include runtime/dependency versions or a commit/tag",
    )

    evidence = report.evidence
    check(
        "observed_output",
        len(evidence.observed_output.strip()) >= 20
        and evidence.observed_output.strip().lower() not in {"ok", "passed", "success"},
        "observed_output must contain the real command output",
    )

    repo_root = Path(report.checkout_path).expanduser()
    checkout_ok = repo_root.is_absolute() and repo_root.is_dir()
    check(
        "checkout_path",
        checkout_ok,
        "checkout_path must be an existing absolute directory",
    )

    if checkout_ok:
        matches, remote_detail = _checkout_matches_repo(repo_root, slug or "")
        check(
            "checkout_matches_repo",
            matches,
            f"checkout does not match the claimed repository: {remote_detail}",
        )
        head = _git_head(repo_root)
        claimed = [h.lower() for h in re.findall(r"\b[0-9a-fA-F]{7,40}\b", report.environment)]
        if head and claimed and not any(head.startswith(claim) for claim in claimed):
            warnings.append(
                f"environment commit(s) {', '.join(claimed)} do not match checkout HEAD {head[:12]}; "
                "report the revision actually tested"
            )
    else:
        check("checkout_matches_repo", False, "checkout unavailable")

    source_ok = False
    source_detail = "checkout unavailable"
    source_line = ""
    if checkout_ok:
        source_ok, source_detail = _read_source_line(
            repo_root, evidence.file_path, evidence.line_number
        )
        source_line = source_detail if source_ok else ""
    check(
        "source_location",
        source_ok,
        f"{evidence.file_path}:{evidence.line_number}: {source_detail}",
    )

    check(
        "minimal_case",
        len(evidence.minimal_case.strip()) >= 20
        and not re.fullmatch(r"\.{3,}", evidence.minimal_case.strip()),
        "minimal_case must be a concrete input, test, or snippet",
    )
    check(
        "build_command",
        len(evidence.build_or_test_command.strip()) >= 4,
        "build_or_test_command must identify how the target is built or run",
    )
    check(
        "dedupe_query",
        len(report.dedupe_query.strip()) >= 8,
        "dedupe_query must be a specific search string",
    )
    clean_matches = [match.strip() for match in report.dedupe_matches if match and match.strip()]
    check(
        "dedupe_checked",
        report.dedupe_checked,
        "prior-art check not recorded: search open and closed issues and pull requests "
        "with oss_guard_search, then set dedupe_checked=true",
    )
    check(
        "dedupe_matches",
        all(DEDUPE_URL_PATTERN.match(match) for match in clean_matches),
        "dedupe_matches must list GitHub issue or pull request URLs "
        "(https://github.com/OWNER/NAME/issues/N or /pull/N)",
    )
    if clean_matches:
        warnings.append(
            "dedupe_matches lists existing items; confirm they are not the same bug "
            "and say how the report differs in checks_performed"
        )
    check(
        "impact",
        len(report.impact.strip()) >= 20,
        "impact must describe who is affected and how badly",
    )
    check(
        "checks_performed",
        len([item for item in report.checks_performed if item and item.strip()]) >= 2,
        "list at least two checks that ruled out alternatives",
    )

    labels = [label for label in report.labels if label and label.strip()]
    check(
        "labels",
        len(labels) <= 5
        and all(1 <= len(label.strip()) <= 50 and "\n" not in label for label in labels),
        "labels must be 1-5 non-empty labels of at most 50 characters",
    )

    secret_texts = [
        report.title,
        report.environment,
        report.expected,
        report.actual,
        report.root_cause,
        report.impact,
        report.workaround,
        report.dedupe_query,
        *report.dedupe_matches,
        evidence.reproduction_command,
        evidence.observed_output,
        evidence.minimal_case,
        evidence.build_or_test_command,
        *report.checks_performed,
        *report.steps,
        *report.labels,
        report.component,
        report.language,
    ]
    hits = _secret_hits(*secret_texts)
    check(
        "no_secrets",
        not hits,
        "possible secret(s) detected: " + ", ".join(hits) + "; redact before filing",
    )

    if not re.search(
        r"\b(?:traceback|exception|error|fatal|panic|assert|failed|failure)\b",
        evidence.observed_output,
        re.IGNORECASE,
    ):
        warnings.append(
            "observed_output contains no obvious failure keyword; confirm it is the real failure and not a success message"
        )

    return {
        "ok": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "checks": checks,
        "source_line": source_line,
    }


def build_issue_body(report: Report, source_line: str = "") -> str:
    evidence = report.evidence

    def code(text: str, language: str = "text") -> str:
        return "````" + language + "\n" + text + "\n````"

    steps = "\n".join(f"{index}. {step}" for index, step in enumerate(report.steps, 1))
    checks = "\n".join(f"- {item}" for item in report.checks_performed if item and item.strip())
    workaround = report.workaround.strip() or "None known."

    return f"""## Summary

{report.title}

- Component: {report.component}
- Language: {report.language}
- Severity: {report.severity}

## Environment

{report.environment}

## Steps to reproduce

{steps}

## Expected

{report.expected}

## Actual

{report.actual}

## Evidence

Reproduction command:

{code(evidence.reproduction_command, "bash")}

Exit code: `{evidence.command_exit_code}`

Observed output:

{code(evidence.observed_output)}

Root cause: {report.root_cause}

Source: `{evidence.file_path}:{evidence.line_number}`

```
{source_line or "source line unavailable"}
```

Minimal reproduction:

{code(evidence.minimal_case)}

Build/test command:

{code(evidence.build_or_test_command, "bash")}

## Impact

{report.impact}

## Workaround

{workaround}

## Checks performed

{checks}
"""


class _GhError(RuntimeError):
    pass


def _gh(args: list[str], input_text: str | None = None, timeout: int = 30) -> str:
    try:
        completed = subprocess.run(
            ["gh", *args],
            input=input_text,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise _GhError("gh executable not found in PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise _GhError(f"gh {' '.join(args)} timed out after {timeout}s") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise _GhError(f"gh {' '.join(args)} failed: {detail[:1000]}")
    return completed.stdout


class _Gh:
    def available(self) -> bool:
        if not shutil.which("gh"):
            return False
        try:
            _gh(["auth", "status"], timeout=10)
        except _GhError:
            return False
        return True

    def repo_exists(self, slug: str) -> bool:
        try:
            data = json.loads(_gh(["repo", "view", slug, "--json", "nameWithOwner"]) or "{}")
        except _GhError as exc:
            text = str(exc)
            if "Could not resolve to a Repository" in text or "not found" in text.lower():
                return False
            raise
        return str(data.get("nameWithOwner", "")).lower() == slug.lower()

    def search(self, slug: str, query: str) -> list[dict[str, Any]]:
        fields = "number,title,url,state,body,createdAt"
        seen: set[str] = set()
        combined: list[dict[str, Any]] = []
        for kind in ("issue", "pr"):
            raw = _gh(
                [
                    kind, "list",
                    "--repo", slug,
                    "--state", "all",
                    "--search", query,
                    "--limit", "30",
                    "--json", fields,
                ]
            )
            try:
                data = json.loads(raw or "[]")
            except json.JSONDecodeError as exc:
                raise _GhError(f"could not parse gh {kind} search output: {exc}") from exc
            for item in data if isinstance(data, list) else []:
                key = str(item.get("url") or id(item))
                if key not in seen:
                    seen.add(key)
                    combined.append(item)
        return combined

    def duplicate_candidates(self, slug: str, report: Report) -> list[dict[str, Any]]:
        return self.search(slug, report.dedupe_query)

    def open_item_count(self, slug: str) -> int | None:
        try:
            raw = _gh(["api", f"repos/{slug}", "--jq", ".open_issues_count"])
        except _GhError:
            return None
        try:
            return int(raw.strip())
        except ValueError:
            return None

    def labels(self, slug: str, requested: list[str]) -> tuple[list[str], list[str]]:
        raw = _gh(["label", "list", "--repo", slug, "--limit", "1000", "--json", "name"])
        try:
            existing = {
                str(item["name"]).lower(): str(item["name"])
                for item in json.loads(raw or "[]")
            }
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise _GhError(f"could not parse gh label output: {exc}") from exc
        applied: list[str] = []
        skipped: list[str] = []
        for label in requested:
            key = label.strip().lower()
            if key in existing:
                applied.append(existing[key])
            else:
                skipped.append(label)
        return applied, skipped

    def create(
        self,
        slug: str,
        report: Report,
        body: str,
        labels: list[str],
    ) -> int:
        args: list[Any] = [
            "issue", "create",
            "--repo", slug,
            "--title", report.title,
            "--body-file", "-",
        ]
        for label in labels:
            args.extend(["--label", label])
        output = _gh(args, input_text=body, timeout=60)
        match = re.search(r"https://github\.com/[^/\s]+/[^/\s]+/issues/(\d+)", output)
        if not match:
            raise _GhError(f"could not parse issue URL from gh output: {output[:500]}")
        return int(match.group(1))

    def view(self, slug: str, number: int) -> dict[str, Any]:
        raw = _gh(
            [
                "issue", "view", str(number),
                "--repo", slug,
                "--json", "number,url,state,title",
            ]
        )
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise _GhError(f"could not parse gh issue view output: {exc}") from exc
        if not isinstance(data, dict):
            raise _GhError("gh issue view returned unexpected JSON")
        return data


def _duplicate_matches(
    report: Report,
    issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not issues:
        return []
    repro_first = report.evidence.reproduction_command.strip().splitlines()[0].strip()
    repro_norm = re.sub(r"\s+", " ", repro_first).lower()
    title_tokens = _tokens(report.title)
    matches: list[dict[str, Any]] = []

    for issue in issues:
        body = re.sub(r"\s+", " ", str(issue.get("body") or "")).lower()
        score = 0.0
        if repro_norm and repro_norm in body:
            score = 1.0
        else:
            candidate_tokens = _tokens(str(issue.get("title") or ""))
            intersection = title_tokens & candidate_tokens
            union = title_tokens | candidate_tokens
            jaccard = len(intersection) / len(union) if union else 0.0
            if len(intersection) >= 2 and jaccard >= 0.6:
                score = 0.6 + 0.4 * jaccard
        if score:
            matches.append({"score": round(score, 3), "issue": issue})

    matches.sort(key=lambda item: item["score"], reverse=True)
    return matches[:5]


def _git_head(checkout: Path) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    head = completed.stdout.strip()
    return head.lower() if completed.returncode == 0 and re.fullmatch(r"[0-9a-fA-F]{40}", head) else None



def search_issues_impl(repo: str, query: str) -> dict[str, Any]:
    slug = _repo_slug(repo)
    if slug is None:
        return {
            "ok": False,
            "stage": "validation",
            "blockers": [f"repo is not an OWNER/NAME GitHub slug: {repo!r}"],
        }
    query = query.strip()
    if len(query) < 3:
        return {
            "ok": False,
            "stage": "validation",
            "blockers": ["query must be at least 3 characters"],
        }
    gh = _Gh()
    if not gh.available():
        return {
            "ok": False,
            "stage": "preflight",
            "blockers": ["gh is not installed or not authenticated"],
        }
    try:
        candidates = gh.search(slug, query)
    except _GhError as exc:
        return {"ok": False, "stage": "github", "blockers": [str(exc)]}

    open_items = gh.open_item_count(slug)
    warnings: list[str] = []
    if open_items is not None and open_items >= 200:
        warnings.append(
            f"{slug} has {open_items} open issues/PRs; duplicates are likely. "
            "Search more queries (symptom, module, file, CWE) before drafting."
        )
    return {
        "ok": True,
        "repo": slug,
        "query": query,
        "count": len(candidates),
        "candidates": candidates,
        "open_items": open_items,
        "warnings": warnings,
        "next": (
            "Read the candidates. Record the GitHub URLs you reviewed in "
            "report.dedupe_matches and set report.dedupe_checked=true."
        ),
    }


def create_issue_impl(
    report: Report,
    confirmed: bool | None = None,
    allow_duplicate: bool | None = None,
) -> dict[str, Any]:
    if confirmed is None:
        confirmed = report.confirmed
    if allow_duplicate is None:
        allow_duplicate = report.allow_duplicate
    validation = validate_report(report)
    if not validation["ok"]:
        return {
            "ok": False,
            "stage": "validation",
            "blockers": validation["blockers"],
            "warnings": validation["warnings"],
        }

    if not confirmed:
        return {
            "ok": False,
            "stage": "confirmation",
            "message": "Evidence gate passed. Ask the user to confirm before creating the issue.",
            "title": report.title,
            "body": build_issue_body(report, validation.get("source_line", "")),
        }

    slug = _repo_slug(report.repo)
    if slug is None:
        return {"ok": False, "stage": "validation", "blockers": ["invalid repository slug"]}

    gh = _Gh()
    if not gh.available():
        return {
            "ok": False,
            "stage": "preflight",
            "blockers": ["gh is not installed or not authenticated"],
        }

    try:
        if not gh.repo_exists(slug):
            return {
                "ok": False,
                "stage": "preflight",
                "blockers": [f"repository not found or not accessible: {slug}"],
            }

        candidates = gh.duplicate_candidates(slug, report)
        matches = _duplicate_matches(report, candidates)
        if matches and not allow_duplicate:
            return {
                "ok": False,
                "stage": "duplicate",
                "blockers": ["a matching issue or pull request already exists"],
                "duplicates": [item["issue"] for item in matches],
                "message": "Pass allow_duplicate=true only after checking that the existing item is not the same bug.",
            }

        applied, skipped = gh.labels(slug, report.labels)
        number = gh.create(
            slug,
            report,
            build_issue_body(report, validation.get("source_line", "")),
            applied,
        )
        try:
            viewed = gh.view(slug, number)
        except _GhError as exc:
            return {
                "ok": False,
                "stage": "readback",
                "created": True,
                "number": number,
                "blockers": [f"issue {number} was created but read-back failed: {exc}"],
            }

        return {
            "ok": True,
            "stage": "created",
            "issue": viewed,
            "url": viewed.get("url"),
            "number": number,
            "labels_applied": applied,
            "labels_skipped": skipped,
            "known_duplicates": [item["issue"] for item in matches] if allow_duplicate else [],
        }
    except _GhError as exc:
        return {"ok": False, "stage": "github", "blockers": [str(exc)]}
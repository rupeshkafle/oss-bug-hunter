"""Evidence gate for open-source bug reports.

The plugin does not decide whether code is buggy. It enforces the evidence a
maintainer needs and keeps issue creation behind an explicit confirmation.
"""

import json

from hermes_sdk import Plugin, ToolCall

from .guard import Report, create_issue_impl, search_issues_impl, validate_report

plugin = Plugin()


@plugin.tool(
    toolset="oss-bug-guard",
    summary="Search open and closed issues and pull requests for prior art",
)
def oss_guard_search(ctx: ToolCall, repo: str, query: str) -> str:
    """Search a GitHub repository for prior art before drafting an issue.

    Runs the same issue and pull-request search that issue creation uses
    (`gh issue list` and `gh pr list`, all states), returns matching items,
    and reports the repository's open item count so a saturated tracker
    warns you to search harder. Read-only: creates and edits nothing. Record
    the URLs you review in `report.dedupe_matches` and set
    `report.dedupe_checked=true`; the evidence gate blocks reports without it.
    """
    return json.dumps(search_issues_impl(repo, query), indent=2)


@plugin.tool(
    toolset="oss-bug-guard",
    summary="Validate an OSS bug report against the evidence gate",
)
def oss_guard_validate(ctx: ToolCall, report: Report) -> str:
    """Check a bug-report draft before it becomes a GitHub issue.

    Returns ok plus blockers, warnings, per-check results, and the cited source
    line. A report is valid only when it has a concrete reproduction command,
    real observed output, a repository-relative file/line that exists, a minimal
    case, a substantive root cause, impact, and at least two exclusion checks.

    Use this first. Fix every blocker before asking the user to confirm a
    publish. This tool creates nothing.
    """
    return json.dumps(validate_report(report), indent=2)


@plugin.tool(
    toolset="oss-bug-guard",
    summary="Create a deduplicated GitHub issue after evidence and confirmation",
)
def oss_guard_create_issue(ctx: ToolCall, report: Report) -> str:
    """Create a GitHub issue only after the evidence gate and explicit confirmation.

    Set report.confirmed to true only after the user has seen the exact
    title/body and said yes; it defaults to false. The tool re-validates,
    checks open and closed issues/PRs for a match, applies only existing
    labels, creates the issue, and reads it back.

    If a duplicate is found, nothing is created; the candidate is returned.
    If validation fails, nothing is created. Do not use this for feature
    requests, docs, style, or unverified claims. A missing gh login is a
    blocker, not a reason to fall back to a direct API call.
    """
    return json.dumps(create_issue_impl(report), indent=2)
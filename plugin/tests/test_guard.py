from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hermes_sdk.testing import FakeServices, TestHost

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def load_plugin():
    spec = importlib.util.spec_from_file_location(
        "oss_bug_guard_plugin",
        PLUGIN_DIR / "__init__.py",
        submodule_search_locations=[str(PLUGIN_DIR)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["oss_bug_guard_plugin"] = module
    spec.loader.exec_module(module)
    return module


PLUGIN = load_plugin()
GUARD = PLUGIN.guard


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "remote", "add", "origin",
             "https://github.com/owner/project.git"],
            check=True,
        )
        source = self.root / "parser" / "batch.py"
        source.parent.mkdir()
        source.write_text(
            "import sys\n"
            "\n"
            "def parse(rows):\n"
            "    if not rows:\n"
            "        pass\n"
            "    total = len(rows) / len(rows)\n"
            "    return total\n"
            "\n"
            "def main():\n"
            "    rows = load()\n"
            "    print(parse(rows))\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    main()\n",
            encoding="utf-8",
        )

    def report(self, **overrides):
        base = {
            "repo": "owner/project",
            "checkout_path": str(self.root),
            "title": "Parser crashes on empty batch input",
            "severity": "high",
            "component": "parser",
            "language": "Python",
            "environment": (
                "Ubuntu 24.04, Python 3.12.3, commit "
                "0123456789abcdef0123456789abcdef01234567"
            ),
            "steps": [
                "Create a CSV file containing one empty record.",
                "Run the batch parser on that file.",
            ],
            "expected": "The parser rejects the empty record with a clear validation error.",
            "actual": "The parser raises ZeroDivisionError and exits with code 1.",
            "root_cause": (
                "The parser divides by the record count before checking for an empty "
                "batch, so an empty input causes ZeroDivisionError instead of a "
                "validation error."
            ),
            "impact": (
                "Any batch containing an empty record fails completely, blocking "
                "overnight imports."
            ),
            "checks_performed": [
                "Reproduced on Python 3.12 and 3.11.",
                "Checked the documented empty-input behavior; it requires a validation error.",
                "Searched open and closed issues for the same traceback; no match.",
            ],
            "evidence": {
                "reproduction_command": "python -m parser.batch input.csv",
                "observed_output": (
                    "Traceback (most recent call last):\n"
                    "  File \"parser/batch.py\", line 6, in parse\n"
                    "    total = len(rows) / len(rows)\n"
                    "ZeroDivisionError: division by zero"
                ),
                "command_exit_code": 1,
                "file_path": "parser/batch.py",
                "line_number": 6,
                "minimal_case": (
                    "Create a CSV with one empty line and run "
                    "`python -m parser.batch input.csv`."
                ),
                "build_or_test_command": "python -m pytest tests/test_batch.py -q",
            },
            "dedupe_query": "parser ZeroDivisionError empty batch",
            "dedupe_checked": True,
            "labels": ["bug"],
        }
        base.update(overrides)
        return base

    def call(self, tool, arguments):
        if isinstance(arguments, dict) and isinstance(arguments.get("report"), dict):
            arguments = arguments["report"]
        with TestHost(PLUGIN.plugin, services=FakeServices()) as host:
            result = host.call_tool(tool, arguments)
        if isinstance(result, str):
            return json.loads(result)
        return result

    def test_good_report_passes(self):
        result = self.call("oss_guard_validate", {"report": self.report()})
        self.assertTrue(result["ok"], result["blockers"])
        self.assertEqual(result["source_line"], "    total = len(rows) / len(rows)")

    def test_generic_title_is_blocked(self):
        result = self.call(
            "oss_guard_validate",
            {"report": self.report(title="incorrect behavior")},
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("title" in blocker for blocker in result["blockers"]))

    def test_missing_source_line_is_blocked(self):
        report = self.report()
        report["evidence"]["line_number"] = 9999
        result = self.call("oss_guard_validate", {"report": report})
        self.assertFalse(result["ok"])
        self.assertTrue(
            any("9999" in blocker or "fewer than" in blocker for blocker in result["blockers"])
        )

    def test_dedupe_check_required(self):
        result = self.call("oss_guard_validate", {"report": self.report(dedupe_checked=False)})
        self.assertFalse(result["ok"])
        self.assertTrue(any("prior-art" in blocker for blocker in result["blockers"]))

    def test_dedupe_matches_require_github_urls(self):
        report = self.report(dedupe_matches=["https://example.com/issue/1"])
        result = self.call("oss_guard_validate", {"report": report})
        self.assertFalse(result["ok"])
        self.assertTrue(any("dedupe_matches" in blocker for blocker in result["blockers"]))

        report = self.report(dedupe_matches=["https://github.com/owner/project/pull/9"])
        result = self.call("oss_guard_validate", {"report": report})
        self.assertTrue(result["ok"], result["blockers"])
        self.assertTrue(any("not the same bug" in warning for warning in result["warnings"]))

    def test_search_reports_candidates_and_saturation(self):
        def fake_run(argv, **kwargs):
            if argv[1:3] == ["auth", "status"]:
                return subprocess.CompletedProcess(argv, 0, "logged in", "")
            if argv[1:3] == ["issue", "list"]:
                return subprocess.CompletedProcess(
                    argv, 0,
                    json.dumps([{"number": 7, "title": "Parser crashes on empty batch input",
                                 "url": "https://github.com/owner/project/issues/7",
                                 "state": "OPEN", "body": "boom", "createdAt": "2026-01-01T00:00:00Z"}]),
                    "")
            if argv[1:3] == ["pr", "list"]:
                return subprocess.CompletedProcess(
                    argv, 0,
                    json.dumps([{"number": 9, "title": "Guard empty batch",
                                 "url": "https://github.com/owner/project/pull/9",
                                 "state": "MERGED", "body": "fix", "createdAt": "2026-01-02T00:00:00Z"}]),
                    "")
            if argv[1:3] == ["api", "repos/owner/project"]:
                return subprocess.CompletedProcess(argv, 0, "412\n", "")
            raise AssertionError(f"unexpected gh command: {argv}")

        original = GUARD.subprocess.run
        GUARD.subprocess.run = fake_run
        self.addCleanup(setattr, GUARD.subprocess, "run", original)

        result = self.call("oss_guard_search", {"repo": "owner/project", "query": "empty batch crash"})
        self.assertTrue(result["ok"], result.get("blockers"))
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["open_items"], 412)
        self.assertTrue(any("duplicates are likely" in warning for warning in result["warnings"]))

    def test_secret_is_blocked(self):
        report = self.report()
        report["evidence"]["observed_output"] += (
            "\n-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----"
        )
        result = self.call("oss_guard_validate", {"report": report})
        self.assertFalse(result["ok"])
        self.assertTrue(any("secret" in blocker.lower() for blocker in result["blockers"]))

    def test_secret_in_steps_and_labels_is_blocked(self):
        report = self.report()
        report["steps"] = ["Run with token ghp_" + "A" * 36, "Observe the crash."]
        result = self.call("oss_guard_validate", {"report": report})
        self.assertFalse(result["ok"])
        self.assertTrue(any("GitHub token" in blocker for blocker in result["blockers"]))

        report = self.report()
        report["labels"] = ["sk_live_" + "B" * 24]
        result = self.call("oss_guard_validate", {"report": report})
        self.assertFalse(result["ok"])
        self.assertTrue(any("Stripe" in blocker for blocker in result["blockers"]))

    def test_checkout_remote_match_is_case_insensitive(self):
        subprocess.run(
            ["git", "-C", str(self.root), "remote", "set-url", "origin",
             "https://github.com/Owner/Project.git"],
            check=True,
        )
        result = self.call("oss_guard_validate", {"report": self.report()})
        self.assertTrue(result["ok"], result["blockers"])

    def test_commit_mismatch_warns(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.root), *args], check=True,
                           capture_output=True)

        git("-c", "user.email=a@b.c", "-c", "user.name=t", "add", "parser/batch.py")
        git("-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-q", "-m", "init")
        result = self.call("oss_guard_validate", {"report": self.report()})
        self.assertTrue(result["ok"], result["blockers"])
        self.assertTrue(any("do not match checkout HEAD" in w for w in result["warnings"]))

        head = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        report = self.report(environment=f"Ubuntu 24.04, Python 3.12.3, commit {head}")
        result = self.call("oss_guard_validate", {"report": report})
        self.assertFalse(any("do not match checkout HEAD" in w for w in result["warnings"]))

    def test_checkout_remote_mismatch_is_blocked(self):
        subprocess.run(
            ["git", "-C", str(self.root), "remote", "set-url", "origin",
             "https://github.com/other/project.git"],
            check=True,
        )
        result = self.call("oss_guard_validate", {"report": self.report()})
        self.assertFalse(result["ok"])
        self.assertTrue(any("does not match" in blocker for blocker in result["blockers"]))

    def test_create_requires_confirmation(self):
        def forbidden(argv, **kwargs):
            if argv[0] == "gh":
                raise AssertionError("gh must not run before confirmation")
            return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project.git\n", "")

        original = GUARD.subprocess.run
        GUARD.subprocess.run = forbidden
        self.addCleanup(setattr, GUARD.subprocess, "run", original)
        result = self.call("oss_guard_create_issue", {"report": self.report()})
        self.assertEqual(result["stage"], "confirmation")
        self.assertIn("Root cause", result["body"])
        self.assertIn("Severity: high", result["body"])

    def test_repo_exists_false_for_missing_repo(self):
        def fake_run(argv, **kwargs):
            return subprocess.CompletedProcess(
                argv,
                1,
                "",
                "GraphQL: Could not resolve to a Repository with the name 'owner/nope'.",
            )

        original = GUARD.subprocess.run
        GUARD.subprocess.run = fake_run
        self.addCleanup(setattr, GUARD.subprocess, "run", original)
        self.assertFalse(GUARD._Gh().repo_exists("owner/nope"))

    def test_create_success(self):
        calls = []

        def fake_run(argv, **kwargs):
            if argv[:2] == ["git", "-C"]:
                return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project.git\n", "")
            calls.append(argv)
            if argv[1:3] == ["auth", "status"]:
                return subprocess.CompletedProcess(argv, 0, "logged in", "")
            if argv[1:3] == ["pr", "list"]:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            if argv[1:3] == ["repo", "view"]:
                return subprocess.CompletedProcess(argv, 0, '{"nameWithOwner":"owner/project"}', "")
            if argv[1:3] == ["issue", "list"]:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            if argv[1:3] == ["label", "list"]:
                return subprocess.CompletedProcess(argv, 0, '[{"name":"bug"}]', "")
            if argv[1:3] == ["issue", "create"]:
                return subprocess.CompletedProcess(
                    argv, 0, "https://github.com/owner/project/issues/42\n", ""
                )
            if argv[1:3] == ["issue", "view"]:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    '{"number":42,"url":"https://github.com/owner/project/issues/42","state":"OPEN","title":"Parser crashes on empty batch input"}',
                    "",
                )
            raise AssertionError(f"unexpected gh command: {argv}")

        original = GUARD.subprocess.run
        GUARD.subprocess.run = fake_run
        self.addCleanup(setattr, GUARD.subprocess, "run", original)

        report = self.report()
        report["confirmed"] = True
        result = self.call("oss_guard_create_issue", {"report": report})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["number"], 42)
        self.assertEqual(result["url"], "https://github.com/owner/project/issues/42")
        self.assertEqual(result["labels_applied"], ["bug"])
        self.assertTrue(any("issue create" in " ".join(argv) for argv in calls))

    def test_create_blocks_duplicate(self):
        create_calls = []

        def fake_run(argv, **kwargs):
            if argv[:2] == ["git", "-C"]:
                return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project.git\n", "")
            if argv[1:3] == ["auth", "status"]:
                return subprocess.CompletedProcess(argv, 0, "logged in", "")
            if argv[1:3] == ["pr", "list"]:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            if argv[1:3] == ["repo", "view"]:
                return subprocess.CompletedProcess(argv, 0, '{"nameWithOwner":"owner/project"}', "")
            if argv[1:3] == ["issue", "list"]:
                body = "Repro:\n```\npython -m parser.batch input.csv\n```\n"
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps([{
                        "number": 7,
                        "title": "Parser crashes on empty batch input",
                        "url": "https://github.com/owner/project/issues/7",
                        "state": "OPEN",
                        "body": body,
                        "createdAt": "2026-01-01T00:00:00Z",
                    }]),
                    "",
                )
            if argv[1:3] == ["issue", "create"]:
                create_calls.append(argv)
                return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project/issues/999\n", "")
            raise AssertionError(f"unexpected gh command: {argv}")

        original = GUARD.subprocess.run
        GUARD.subprocess.run = fake_run
        self.addCleanup(setattr, GUARD.subprocess, "run", original)

        report = self.report()
        report["confirmed"] = True
        result = self.call("oss_guard_create_issue", {"report": report})
        self.assertEqual(result["stage"], "duplicate")
        self.assertEqual(result["duplicates"][0]["number"], 7)
        self.assertEqual(create_calls, [])

    def test_create_allows_verified_duplicate(self):
        def fake_run(argv, **kwargs):
            if argv[:2] == ["git", "-C"]:
                return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project.git\n", "")
            if argv[1:3] == ["auth", "status"]:
                return subprocess.CompletedProcess(argv, 0, "logged in", "")
            if argv[1:3] == ["pr", "list"]:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            if argv[1:3] == ["repo", "view"]:
                return subprocess.CompletedProcess(argv, 0, '{"nameWithOwner":"owner/project"}', "")
            if argv[1:3] == ["issue", "list"]:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps([{
                        "number": 7,
                        "title": "Parser crashes on empty batch input",
                        "url": "https://github.com/owner/project/issues/7",
                        "state": "CLOSED",
                        "body": "python -m parser.batch input.csv",
                        "createdAt": "2026-01-01T00:00:00Z",
                    }]),
                    "",
                )
            if argv[1:3] == ["label", "list"]:
                return subprocess.CompletedProcess(argv, 0, '[{"name":"bug"}]', "")
            if argv[1:3] == ["issue", "create"]:
                return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project/issues/43\n", "")
            if argv[1:3] == ["issue", "view"]:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    '{"number":43,"url":"https://github.com/owner/project/issues/43","state":"OPEN","title":"Parser crashes on empty batch input"}',
                    "",
                )
            raise AssertionError(f"unexpected gh command: {argv}")

        original = GUARD.subprocess.run
        GUARD.subprocess.run = fake_run
        self.addCleanup(setattr, GUARD.subprocess, "run", original)

        report = self.report()
        report["confirmed"] = True
        report["allow_duplicate"] = True
        result = self.call("oss_guard_create_issue", {"report": report})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["number"], 43)
        self.assertEqual(result["known_duplicates"][0]["number"], 7)


    def test_create_blocks_pr_duplicate(self):
        def fake_run(argv, **kwargs):
            if argv[:2] == ["git", "-C"]:
                return subprocess.CompletedProcess(argv, 0, "https://github.com/owner/project.git\n", "")
            if argv[1:3] == ["auth", "status"]:
                return subprocess.CompletedProcess(argv, 0, "logged in", "")
            if argv[1:3] == ["repo", "view"]:
                return subprocess.CompletedProcess(argv, 0, '{"nameWithOwner":"owner/project"}', "")
            if argv[1:3] == ["issue", "list"]:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            if argv[1:3] == ["pr", "list"]:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps([{
                        "number": 9,
                        "title": "Parser crashes on empty batch input",
                        "url": "https://github.com/owner/project/pull/9",
                        "state": "MERGED",
                        "body": "python -m parser.batch input.csv",
                        "createdAt": "2026-01-01T00:00:00Z",
                    }]),
                    "",
                )
            if argv[1:3] == ["issue", "create"]:
                raise AssertionError("must not create when a PR matches")
            raise AssertionError(f"unexpected gh command: {argv}")

        original = GUARD.subprocess.run
        GUARD.subprocess.run = fake_run
        self.addCleanup(setattr, GUARD.subprocess, "run", original)

        report = self.report()
        report["confirmed"] = True
        result = self.call("oss_guard_create_issue", {"report": report})
        self.assertEqual(result["stage"], "duplicate")
        self.assertEqual(result["duplicates"][0]["number"], 9)


if __name__ == "__main__":
    unittest.main()
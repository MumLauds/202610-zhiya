import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from validation import FULL, changed_paths, results_valid, select


class ValidationTests(unittest.TestCase):
    def test_change_routes(self):
        cases = [
            (["README.md", "docs/requirements/需求.md", "docs/production-readiness/gate.md"], set()),
            (["docs/testing/g15/local-restore/test_restore_checks.py"], FULL),
            (["frontend/src/pages/ReaderPage.vue"], {"frontend", "browser"}),
            (["frontend/tests/mobileWriteRecovery.test.js", "frontend/mobile/App.test.js"], {"frontend"}),
            (["backend/tests/test_yaya_agent2_api.py", "database/tests/test_database.py"], {"backend"}),
            (["frontend/index.html", "backend/tests/test_yaya_budget.py"], {"backend", "frontend", "browser"}),
            (["backend/app/services/yaya_agent.py"], FULL),
            (["backend/app/api/v1/child_profiles.py"], FULL),
            (["database/schema.sql"], FULL),
            (["infra/hk/deploy.sh"], {"deploy", "staging"}),
            (["infra/hk/Web.Dockerfile"], {"deploy", "staging", "frontend", "browser"}),
            (["infra/staging/gate1_local_browser.py"], {"frontend", "browser"}),
            (["infra/staging/static_caret_browser.py"], {"frontend", "browser"}),
            (["infra/staging/seed.py"], {"deploy", "staging", "frontend", "browser"}),
            (["infra/staging/dialogue_cases.py"], {"backend", "deploy", "staging"}),
            (["infra/staging/natural_conversation_probe.py"], {"backend", "deploy", "staging"}),
            ([".github/workflows/deploy-hk.yml"], FULL),
            (["docs/standards/style.md", "unexpected.file"], FULL),
            ([], FULL),
        ]
        for paths, expected in cases:
            with self.subTest(paths=paths):
                self.assertEqual(select(paths), expected)

    def test_each_frontend_packaging_change_builds_the_staging_image(self):
        for name in ("vite.config.js", "package.json", "package-lock.json", ".npmrc", ".dockerignore"):
            with self.subTest(name=name):
                self.assertEqual(select([f"frontend/{name}"]), {"frontend", "browser", "staging"})

    def test_pr_diff_preserves_rename_source_and_utf8(self):
        event = json.dumps({"pull_request": {"base": {"sha": "base"}, "head": {"sha": "head"}}})
        changed = ["backend/app/core.py", "docs/standards/迁移.md"]
        with patch.object(Path, "read_text", return_value=event), patch(
            "validation.git", side_effect=[b"base head\n", ("\0".join(changed) + "\0").encode()]
        ) as git:
            self.assertEqual(changed_paths(Path("event.json")), changed)
            git.assert_called_with("diff", "--name-only", "--no-renames", "-z", "base", "HEAD", "--")
        with patch.object(Path, "read_text", return_value=event), patch("validation.git", return_value=b"old head"):
            with self.assertRaises(ValueError):
                changed_paths(Path("event.json"))

    def test_release_verifier_gate(self):
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/deploy-hk.yml"
        job = re.search(r"^  verify:\n((?:    [^\n]*\n|\n)+)", workflow.read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(job)
        conditions = re.findall(r"^    if: \$\{\{ (.+?) \}\}$", job[1], re.M)
        self.assertEqual(len(conditions), 1)
        clauses = [clause.strip() for clause in conditions[0].split("&&")]

        main = "refs/heads/main"
        # Each case includes a planned upstream skip, so Actions' success() is false.
        cases = [
            ("push", main, "success", False, True),
            ("workflow_dispatch", main, "success", False, True),
            ("push", main, "failure", False, False),
            ("push", main, "skipped", False, False),
            ("push", main, "success", True, False),
            ("workflow_dispatch", "refs/heads/feature", "success", False, False),
            ("pull_request", main, "success", False, False),
        ]
        for event, ref, validation, cancelled, expected in cases:
            with self.subTest(event=event, ref=ref, validation=validation, cancelled=cancelled):
                values = {
                    "!cancelled()": not cancelled,
                    "success()": False,
                    "needs.validate.result == 'success'": validation == "success",
                    "github.event_name != 'pull_request'": event != "pull_request",
                    "github.ref == 'refs/heads/main'": ref == main,
                }
                self.assertFalse(set(clauses) - values.keys(), "unrecognized release gate clause")
                # Without a status function Actions implicitly adds success().
                explicit_status = "!cancelled()" in clauses or "success()" in clauses
                self.assertEqual(explicit_status and all(values[clause] for clause in clauses), expected)

    def test_required_check_rejects_failed_or_unexpectedly_skipped_jobs(self):
        needs = {job: {"result": "skipped"} for job in ("backend", "frontend", "integration", "browser")}
        outputs = dict.fromkeys(FULL, "false")
        needs["plan"] = {"result": "success", "outputs": outputs}
        self.assertTrue(results_valid(needs))  # docs only
        outputs["backend"] = "true"
        for result in ("skipped", "failure", "cancelled"):
            with self.subTest(result=result):
                needs["backend"]["result"] = result
                self.assertFalse(results_valid(needs))
        needs["backend"]["result"] = "success"
        self.assertTrue(results_valid(needs))
        outputs.pop("deploy")
        self.assertFalse(results_valid(needs))
        needs["plan"]["result"] = "failure"
        self.assertFalse(results_valid(needs))

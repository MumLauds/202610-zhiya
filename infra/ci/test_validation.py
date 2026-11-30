import json
from pathlib import Path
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
            (["infra/staging/seed.py"], {"deploy", "staging", "frontend", "browser"}),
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

    def test_release_verifier_requires_explicit_gate_success(self):
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/deploy-hk.yml"
        verifier = workflow.read_text(encoding="utf-8").split("\n  verify:\n", 1)[1]
        # A planned skip in the validation graph must not supply an implicit success() gate.
        self.assertIn("    if: ${{ !cancelled() && needs.validate.result == 'success' &&", verifier)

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

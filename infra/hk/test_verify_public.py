import io
import json
from pathlib import Path
from subprocess import CalledProcessError
import unittest
from unittest.mock import patch

import verify_public


class PublicReleaseTests(unittest.TestCase):
    site = "https://example.invalid"
    sha = "a" * 40
    run_id = "123-4"

    def setUp(self):
        self.summary = io.StringIO()
        self.receipt = json.dumps({"revision": self.sha, "run": self.run_id})
        self.receipts = [self.receipt]
        self.calls = []
        self.sleep = self.enterContext(patch.object(verify_public, "sleep"))
        self.enterContext(patch.object(verify_public, "command", side_effect=self.respond))

    def respond(self, *args):
        if args[0] == "gh":
            self.calls.append("main")
            return self.sha
        url = args[-1]
        if url.startswith(f"{self.site}/_deployment/current.json?v={self.run_id}-"):
            self.calls.append("receipt")
            return self.receipts.pop(0) if len(self.receipts) > 1 else self.receipts[0]
        if url == f"{self.site}/api/v1/health":
            self.calls.append("health")
            return '{"data":{"status":"ok"}}'
        self.assertEqual(url, f"{self.site}/api/v1/admin/story-versions")
        self.calls.append("admin")
        result = self.admin.pop(0)
        if isinstance(result, Exception):
            raise result
        status, headers = result
        Path(args[args.index("--dump-header") + 1]).write_text(headers, encoding="utf-8")
        return status

    def verify(self):
        verify_public.verify(self.site, "MumLauds/202610-zhiya", self.sha, self.run_id, self.summary)

    def test_admin_timeout_or_transient_status_retries_entire_round(self):
        for first in (CalledProcessError(28, "curl"), ("503", "")):
            with self.subTest(first=first):
                self.admin = [first, ("401", "")]
                self.calls.clear()
                self.summary = io.StringIO()
                self.sleep.reset_mock()
                self.verify()
                self.assertEqual(self.calls, ["main", "receipt", "health", "admin"] * 2)
                self.assertEqual(self.sleep.call_count, 1)
                self.assertIn(self.receipt, self.summary.getvalue())

    def test_incorrect_admin_permissions_fail_without_retry(self):
        for status, headers, error in (
            ("200", "", "expected 401"),
            ("401", 'WWW-Authenticate: Basic realm="test"', "Basic authentication"),
        ):
            with self.subTest(status=status):
                self.admin = [(status, headers)]
                with self.assertRaisesRegex(SystemExit, error):
                    self.verify()
                self.sleep.assert_not_called()
                self.assertEqual(self.summary.getvalue(), "")

    def test_old_attempt_receipt_cannot_release(self):
        self.receipts = [json.dumps({"revision": self.sha, "run": "123-3"}), self.receipt]
        self.admin = [("401", "")]
        self.verify()
        self.assertEqual(self.calls, ["main", "receipt", "main", "receipt", "health", "admin"])
        self.assertIn(self.receipt, self.summary.getvalue())

    def test_timeout_budget_expires_without_success(self):
        self.admin = [CalledProcessError(28, "curl")]
        with patch.object(verify_public, "monotonic", side_effect=[0, 0, 28 * 60, 28 * 60]):
            with self.assertRaisesRegex(SystemExit, "deadline"):
                self.verify()
        self.assertEqual(self.summary.getvalue(), "")


if __name__ == "__main__":
    unittest.main()

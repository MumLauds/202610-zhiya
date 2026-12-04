import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("storage", Path(__file__).with_name("release-storage.py"))
storage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(storage)


class StoragePolicyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch_root = patch.object(storage, "ROOT", self.root)
        patch_root.start()
        self.addCleanup(patch_root.stop)

    def test_disk_threshold_and_existing_recovery(self):
        with patch.object(storage.shutil, "disk_usage", return_value=SimpleNamespace(free=4 * 1024**3)), \
                patch.object(storage, "output") as command:
            self.assertEqual(storage.preflight(), 0)
            command.assert_not_called()
        with patch.object(storage.shutil, "disk_usage", return_value=SimpleNamespace(free=4 * 1024**3 - 1)), \
                patch.object(storage, "output", side_effect=["a" * 40, "123-1"]) as command, \
                patch.object(storage, "retire") as retire:
            self.assertEqual(storage.preflight(), 1)
            retire.assert_called_once()
            (self.root / "pending").touch()
            self.assertEqual(storage.preflight(), 0)
            self.assertEqual(command.call_count, 2)

    def test_verified_release_retirement(self):
        shas = [character * 40 for character in "abcdef"]
        ids = ["sha256:" + f"{index:064x}" for index in range(12)]
        tags = []
        for index, sha in enumerate(shas):
            manifest = self.root / "releases" / sha / "images"
            manifest.parent.mkdir(parents=True)
            pair = ids[2 * index:2 * index + 2]
            manifest.write_text("\n".join(pair))
            os.utime(manifest, (100 if index != 5 else 300,) * 2)
            tags.extend(f"{image} zhiya-{component}:main-{sha}" for component, image in zip(("api", "web"), pair))
        tags.append(f"{ids[8]} other:alias")
        state = dict(revision=shas[0], previous=shas[1], run="123-1", backend=ids[0], web=ids[1])
        current = self.root / "releases" / shas[0] / "current.json"
        current.write_text(json.dumps(state))
        os.utime(current, (200, 200))
        (self.root / "public").mkdir()
        for path in (self.root / "public" / "current.json", self.root / "last-success.json"):
            path.write_bytes(current.read_bytes())
        (self.root / "release.lock").touch()
        fcntl = SimpleNamespace(flock=lambda *args: None, LOCK_EX=1, LOCK_NB=2)
        attempt = dict(head_sha=shas[0], head_branch="main", path=".github/workflows/deploy-hk.yml", conclusion="success")
        jobs = {"jobs": [dict(name=name, conclusion="success") for name in ("Validate release", "Verify Hong Kong release")]}
        observations = ["\n".join(tags), "back web other", "\n".join(ids[:2] + ids[6:8]), f"true {ids[0]}\ntrue {ids[1]}"]
        expected = [f"zhiya-api:main-{shas[2]}", f"zhiya-web:main-{shas[2]}", f"zhiya-web:main-{shas[4]}"]
        with patch.dict(sys.modules, {"fcntl": fcntl}), patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "demo", "ZHIYA_DOMAIN": "example.invalid"}), \
                patch.object(storage, "output", side_effect=observations + [ids[4], "", ids[5], "", ids[9], ""]) as command, \
                patch.object(storage, "read_json", side_effect=[attempt, jobs, state]):
            storage.retire()
            removals = [call.args for call in command.call_args_list if call.args[:3] == ("docker", "image", "rm")]
            self.assertEqual(removals, [("docker", "image", "rm", "--no-prune", tag) for tag in expected])
        with patch.dict(sys.modules, {"fcntl": fcntl}), patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "demo", "ZHIYA_DOMAIN": "example.invalid"}), \
                patch.object(storage, "output", side_effect=observations) as command, \
                patch.object(storage, "read_json", side_effect=[attempt, jobs, {**state, "run": "123-2"}]):
            storage.retire()
            self.assertEqual(command.call_count, len(observations))

    def test_same_revision_recovers_last_distinct_pair_and_rejects_missing_evidence(self):
        old, current = "1" * 40, "2" * 40
        pair = ["sha256:" + c * 64 for c in "ab"]
        release = self.root / "releases" / current
        release.mkdir(parents=True)
        previous = release.parent / old
        previous.mkdir()
        (previous / "images").write_text("\n".join(pair))
        state = {"revision": current, "previous": current, "run": "100-10"}
        for attempt, before in [("100-9", old), ("100-10", current), ("101-1", "3" * 40)]:
            (release / f"attempt-{attempt}").write_text("\n".join(["backup", *pair, before]))
        self.assertEqual(storage.rollback_images(state, release), pair)
        (previous / "images").write_text("wrong IDs")
        with self.assertRaises(ValueError):
            storage.rollback_images(state, release)
        (release / "attempt-100-9").unlink()
        with self.assertRaises(ValueError):
            storage.rollback_images(state, release)

    def test_preview_grace_merge_pins_containers_and_retags(self):
        (self.root / "preview-retention.json").write_text('{"163":["ddddddd"]}')
        tags = {ch: {f"zhiya-pr163/backend:{ch * 7}"} for ch in "abcdef"}
        tags["b"].add("other:alias")
        tags["f"] = {"zhiya-pr190/web:fffffff"}
        now = 1800000000
        meta = {"number": 163, "base": {"repo": {"full_name": storage.REPO}}, "merged_at": None}
        with patch.object(time, "time", return_value=now), patch.object(storage, "read_json") as github:
            self.assertEqual(storage.preview_candidates(tags, {"c"}), [])
            github.assert_not_called()
        tags["new-id"] = tags.pop("e")
        with patch.object(time, "time", return_value=now + 8 * 86400), patch.object(storage, "read_json", return_value=meta):
            self.assertEqual(storage.preview_candidates(tags, {"c"}), [])
            meta["merged_at"] = datetime.fromtimestamp(now + 7 * 86400, timezone.utc).isoformat()
            self.assertEqual(storage.preview_candidates(tags, {"c"}), [])
            meta["merged_at"] = "2020-01-01T00:00:00Z"
            self.assertEqual(storage.preview_candidates(tags, {"c"}), ["zhiya-pr163/backend:aaaaaaa"])
            meta["base"]["repo"]["full_name"] = "other/repo"
            self.assertEqual(storage.preview_candidates(tags, {"c"}), [])

    def test_budget_rechecks_after_cleanup_and_warm_reuse(self):
        gib = 1024 ** 3
        (self.root / "build-peaks.json").write_text(json.dumps({"completed": [5*gib], "failed": 6*gib}))
        with patch.object(storage, "storage_paths", return_value=["root", "images"]), \
                patch.object(storage, "free_space", side_effect=[{"root": 11*gib, "images": 9*gib},
                    {"root": 11*gib, "images": 9*gib}, {"root": 10*gib}, {"root": 4*gib}]), \
                patch.object(storage, "retire_locked") as retire:
            with self.assertRaisesRegex(RuntimeError, "Insufficient"):
                storage.check_space(True, "a" * 40)
            self.assertEqual(storage.check_space(True, "a" * 40), {"root": 10*gib})
            self.assertEqual(storage.check_space(False, "a" * 40), {"root": 4*gib})
            retire.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "Linux build sampler uses a pipe")
    def test_sampler_persists_failed_and_recent_successful_peaks(self):
        for marker, used in [(b"", 12), (b"complete\n", 5)]:
            read, write = os.pipe()
            with os.fdopen(write, "wb") as writer:
                writer.write(marker)
            with os.fdopen(read, "rb") as reader, patch.object(storage, "free_space", return_value={"p": 100-used}):
                storage.sample_build({"p": 100}, reader)
            self.assertEqual(storage.peak_history(), {"completed": [5] if marker else [], "failed": 0 if marker else 12})


if __name__ == "__main__":
    unittest.main()

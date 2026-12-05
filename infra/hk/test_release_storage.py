import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError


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

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux host installer uses flock")
    def test_installer_restores_old_files_and_site_pins_on_reload_failure(self):
        from install_storage import install
        source = Path(__file__).resolve().parent
        units = self.root / "systemd" / "zhiya-deploy.service.d"
        site = self.root / "preview-retention.json"
        site.write_text('{"163":["abcdef0"],"99":[]}')
        previous = self.root / "backup.py"
        previous.write_text("# previous policy")
        reloads = []

        def control(*args):
            if args[0] == "show":
                return "inactive"
            reloads.append(args)
            if len(reloads) == 1:
                raise subprocess.CalledProcessError(1, args)

        with self.assertRaises(subprocess.CalledProcessError):
            install(source, self.root, units, control)
        self.assertEqual(len(reloads), 2)
        self.assertEqual(json.loads(site.read_text()), {"163": ["abcdef0"], "99": []})
        self.assertEqual(previous.read_text(), "# previous policy")
        self.assertFalse((units / "30-release-storage.conf").exists())
        self.assertFalse((self.root / "deploy.sh").exists())
        install(source, self.root, units, control)
        self.assertEqual(json.loads(site.read_text()), {"163": ["3a06175", "abcdef0"], "99": []})
        self.assertEqual((self.root / "deploy.sh").stat().st_mode & 0o777, 0o750)
        self.assertEqual((units / "30-release-storage.conf").read_bytes(), (source / "30-release-storage.conf").read_bytes())
        for marker in ("pending", "history-hold"):
            (self.root / marker).touch()
            with self.assertRaisesRegex(RuntimeError, "recovery"):
                install(source, self.root, units, control)
            (self.root / marker).unlink()
        with self.assertRaisesRegex(RuntimeError, "inactive"):
            install(source, self.root, units, lambda *args: "active")

    def test_invalid_pin_file_aborts_retirement(self):
        path = self.root / "preview-retention.json"
        for bad in ('{"0163":[]}', '{"163":["oops"]}', '{"163":"1234567"}', 'null', '{'):
            path.write_text(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                storage.preview_candidates({}, set())

    def test_release_and_docker_share_one_device_and_containerd_has_its_own(self):
        docker_root = self.root / "docker"
        containerd = Path("/var/lib/containerd")
        devices = {self.root: 11, docker_root: 11, containerd: 12}
        with patch.object(storage, "output", return_value=str(docker_root)), \
                patch.object(Path, "is_dir", return_value=True), \
                patch.object(Path, "stat", lambda path: SimpleNamespace(st_dev=devices[path])):
            paths = storage.storage_paths()
            self.assertEqual(sorted(devices[Path(path)] for path in paths), [11, 12])

    def test_disk_threshold_and_existing_recovery(self):
        with patch.object(storage, "storage_paths", return_value=[self.root]), \
                patch.object(storage.shutil, "disk_usage", return_value=SimpleNamespace(free=4 * 1024**3)), \
                patch.object(storage, "output") as command:
            self.assertEqual(storage.preflight(), 0)
            command.assert_not_called()
        with patch.object(storage, "storage_paths", return_value=[self.root]), \
                patch.object(storage.shutil, "disk_usage", return_value=SimpleNamespace(free=4 * 1024**3 - 1)), \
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
                patch.object(storage, "output", side_effect=observations + [item for tag, idx in zip(expected, (4, 5, 9))
                    for item in (json.dumps({"Id": ids[idx], "RepoTags": [tag]}), "")]) as command, \
                patch.object(storage, "urlopen", side_effect=[io.BytesIO(json.dumps(value).encode())
                    for value in (attempt, jobs)]) as github, \
                patch.object(storage.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps(state))) as curl:
            storage.retire()
            removals = [call.args for call in command.call_args_list if call.args[:3] == ("docker", "image", "rm")]
            self.assertEqual(removals, [("docker", "image", "rm", "--no-prune", tag) for tag in expected])
            actions = f"https://api.github.com/repos/{storage.REPO}/actions/runs/123/attempts/1"
            self.assertEqual([call.args[0].full_url for call in github.call_args_list], [actions, f"{actions}/jobs"])
            curl.assert_called_once_with(
                ["/usr/bin/curl", "--disable", "--noproxy", "*", "--fail", "--silent", "--show-error",
                 "--connect-timeout", "3", "--max-time", "8", "--resolve", "example.invalid:443:127.0.0.1",
                 "https://example.invalid/_deployment/current.json?run=123-1"],
                check=True, capture_output=True, text=True, encoding="utf-8", timeout=10,
            )
        with patch.dict(sys.modules, {"fcntl": fcntl}), patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "demo", "ZHIYA_DOMAIN": "example.invalid"}), \
                patch.object(storage, "read_json", side_effect=lambda url: jobs if url.endswith("/jobs") else attempt):
            wrong_values = dict(revision=shas[2], backend=ids[2], web=ids[3], previous=shas[2], run="123-2")
            bodies = [("", "invalid local receipt JSON"), ("{", "invalid local receipt JSON"),
                      ("[]", "invalid local receipt JSON"),
                      (json.dumps({key: value for key, value in state.items() if key != "revision"}), "local receipt mismatch")]
            bodies.extend((json.dumps({**state, key: value}), "local receipt mismatch")
                          for key, value in wrong_values.items())
            for body, message in bodies:
                with self.subTest(body=body), patch.object(storage, "output", side_effect=observations) as command, \
                        patch.object(storage.subprocess, "run", return_value=SimpleNamespace(stdout=body)), \
                        patch.object(sys, "stderr", new_callable=io.StringIO) as log:
                    storage.retire()
                    self.assertEqual(command.call_count, len(observations))
                    self.assertIn(message, log.getvalue())
            # curl --fail uses exit 22 for both HTTP 403 and 404; 7/28 are connection/timeout.
            errors = [(subprocess.CalledProcessError(code, "curl"), "local Caddy receipt unavailable")
                      for code in (7, 22, 28)]
            errors.extend([
                (subprocess.CalledProcessError(60, "curl"), "local receipt TLS verification failed"),
                (subprocess.TimeoutExpired("curl", 10), "local Caddy receipt unavailable"),
                (FileNotFoundError(), "local Caddy receipt unavailable"),
            ])
            for error, message in errors:
                with self.subTest(error=error), patch.object(storage, "output", side_effect=observations) as command, \
                        patch.object(storage.subprocess, "run", side_effect=error), \
                        patch.object(sys, "stderr", new_callable=io.StringIO) as log:
                    storage.retire()
                    self.assertEqual(command.call_count, len(observations))
                    self.assertIn(message, log.getvalue())
        with patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "demo", "ZHIYA_DOMAIN": "example.invalid"}):
            api_failures = [
                [URLError("timed out")],
                [io.BytesIO(json.dumps(attempt).encode()), URLError("timed out")],
                [io.BytesIO(json.dumps(attempt).encode()), io.BytesIO(b"{")],
            ]
            api_failures.extend([io.BytesIO(json.dumps(attempt).encode()),
                                 io.BytesIO(json.dumps({"jobs": [job]}).encode())]
                                for job in jobs["jobs"])
            api_failures.extend([io.BytesIO(json.dumps({**attempt, field: wrong}).encode())]
                                for field, wrong in (("head_sha", shas[2]), ("head_branch", "other"),
                                                     ("path", ".github/workflows/other.yml"), ("conclusion", "failure")))
            for responses in api_failures:
                with self.subTest(responses=responses), patch.object(storage, "output", side_effect=observations) as command, \
                        patch.object(storage, "urlopen", side_effect=responses), \
                        patch.object(storage.subprocess, "run") as curl, \
                        patch.object(sys, "stderr", new_callable=io.StringIO):
                    storage.retire_locked()
                    self.assertEqual(command.call_count, len(observations))
                    curl.assert_not_called()
        with patch.object(storage, "output", side_effect=observations) as command, \
                patch.object(storage, "preview_candidates", side_effect=storage.GitHubVerificationError), \
                patch.object(storage.subprocess, "run") as curl, \
                patch.object(sys, "stderr", new_callable=io.StringIO) as log:
            storage.retire_locked()
            self.assertEqual(command.call_count, 3)
            curl.assert_not_called()
            self.assertIn("GitHub preview verification unavailable", log.getvalue())
        for marker in ("pending", "history-hold"):
            (self.root / marker).touch()
            with patch.object(storage, "output") as command:
                storage.retire_locked()
                command.assert_not_called()
            (self.root / marker).unlink()
        def lock_is_held(*args):
            raise BlockingIOError

        held_lock = SimpleNamespace(flock=lock_is_held, LOCK_EX=1, LOCK_NB=2)
        with patch.dict(sys.modules, {"fcntl": held_lock}), patch.object(storage, "output") as command:
            storage.retire()
            command.assert_not_called()

    def test_local_receipt_rejects_invalid_target_before_curl(self):
        with patch.object(storage.subprocess, "run") as curl, patch.object(sys, "stderr", new_callable=io.StringIO):
            for domain, run in (("https://example.invalid", "123-1"), ("example.invalid:443", "123-1"),
                                ("example.invalid/path", "123-1"), ("", "123-1"), ("example.invalid", "123-1?x=2")):
                with self.subTest(domain=domain, run=run):
                    self.assertIsNone(storage.read_local_receipt(domain, run))
            curl.assert_not_called()

    def test_preview_ids_in_release_manifests_and_attempts_are_protected(self):
        sha, previous = "a" * 40, "b" * 40
        ids = ["sha256:" + f"{i:064x}" for i in range(8)]
        state = dict(revision=sha, previous=previous, run="123-1", backend=ids[0], web=ids[1])
        release = self.root / "releases" / sha
        old = release.parent / previous
        for folder in (release, old, self.root / "public"):
            folder.mkdir(parents=True)
        for path in (self.root / "last-success.json", self.root / "public/current.json", release / "current.json"):
            path.write_text(json.dumps(state))
        (old / "images").write_text("\n".join(ids[2:4]))
        (release / "attempt-10-1").write_text("\n".join(("some-backup", *ids[4:6], "c" * 40)))
        (release / "images").write_text("\n".join(ids[:2]))
        listing = "\n".join(f"{image} zhiya-pr163/web:{n:07x}" for n, image in enumerate(ids))
        with patch.object(storage, "output", side_effect=[listing, "back web stopped", "\n".join([*ids[:2], ids[6]])]), \
                patch.object(storage, "preview_candidates", return_value=[]) as previews:
            storage.retire_locked()
        self.assertEqual(previews.call_args.args[1], set(ids[:7]))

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
        image = lambda ch: "sha256:" + ch * 64
        tags = {image(ch): {f"zhiya-pr163/backend:{ch * 7}"} for ch in "abcdef"}
        tags[image("b")].add("other:alias")
        tags[image("f")] = {"zhiya-pr190/web:fffffff"}
        now = 1800000000
        meta = {"number": 163, "base": {"repo": {"full_name": storage.REPO}}, "state": "open", "merged_at": None}
        with patch.object(time, "time", return_value=now), patch.object(storage, "read_json") as github:
            self.assertEqual(storage.preview_candidates(tags, {image("c")}), [])
            github.assert_not_called()
        tags[image("0")] = tags.pop(image("e"))
        def github(url):
            return [meta] if "/commits/" in url else meta

        with patch.object(time, "time", return_value=now + 8 * 86400), patch.object(storage, "read_json", side_effect=github), \
                patch.object(storage, "output", return_value="a" * 40):
            self.assertEqual(storage.preview_candidates(tags, {image("c")}), [])
            meta["state"] = "closed"
            meta["merged_at"] = datetime.fromtimestamp(now + 7 * 86400, timezone.utc).isoformat()
            self.assertEqual(storage.preview_candidates(tags, {image("c")}), [])
            meta["merged_at"] = "2020-01-01T00:00:00Z"
            self.assertEqual(storage.preview_candidates(tags, {image("c")}), ["zhiya-pr163/backend:aaaaaaa"])
            with patch.object(storage, "read_json", side_effect=OSError("GitHub unavailable")), self.assertRaises(OSError):
                storage.preview_candidates(tags, {image("c")})
            with patch.object(storage, "output", return_value="<no value>"):
                self.assertEqual(storage.preview_candidates(tags, {image("c")}), [])
            meta["base"]["repo"]["full_name"] = "other/repo"
            self.assertEqual(storage.preview_candidates(tags, {image("c")}), [])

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

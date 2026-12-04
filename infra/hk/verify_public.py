"""Verify an exact release attempt from the public site within the Actions job."""

import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep


class RetryProbe(Exception):
    """This round did not establish release readiness."""


def command(*args):
    return subprocess.run(args, check=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE, timeout=12).stdout


def probe(url, *options):
    return command("curl", "--silent", "--show-error", "--max-time", "10", *options, url)


def object_response(body):
    value = json.loads(body)
    return value if isinstance(value, dict) else {}


def verify(site, repository, sha, run, summary):
    deadline = monotonic() + 28 * 60
    with TemporaryDirectory() as temporary:
        headers = Path(temporary) / "admin-headers"
        attempt = 0
        while monotonic() < deadline:
            attempt += 1
            stage = "GitHub main"
            try:
                latest = command("gh", "api", f"repos/{repository}/git/ref/heads/main", "--jq", ".object.sha").strip()
                if not re.fullmatch(r"[0-9a-f]{40}", latest):
                    raise RetryProbe("missing or invalid revision")
                if latest != sha:
                    summary.write("Superseded by a newer main\n")
                    return

                stage = "deployment receipt"
                receipt_body = probe(f"{site}/_deployment/current.json?v={run}-{attempt}", "--fail")
                receipt = object_response(receipt_body)
                if receipt.get("revision") != sha or receipt.get("run") != run:
                    raise RetryProbe("revision or run does not match this release")

                stage = "health endpoint"
                health = object_response(probe(f"{site}/api/v1/health", "--fail")).get("data")
                if not isinstance(health, dict) or health.get("status") != "ok":
                    raise RetryProbe("response does not report ok")

                stage = "anonymous admin endpoint"
                status = probe(f"{site}/api/v1/admin/story-versions", "--dump-header", str(headers),
                               "--output", os.devnull, "--write-out", "%{http_code}")
                if status in {"408", "429"} or re.fullmatch(r"5[0-9]{2}", status):
                    raise RetryProbe(f"HTTP {status}")
                if status != "401":
                    raise SystemExit(f"Anonymous admin returned HTTP {status}, expected 401")
                if re.search(r"^www-authenticate:[ \t]*(?:.*,[ \t]*)?basic(?:[ \t]|$)",
                             headers.read_text(encoding="latin-1"), re.IGNORECASE | re.MULTILINE):
                    raise SystemExit("Anonymous admin returned a Basic authentication challenge")
            except (RetryProbe, subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
                print(f"Retrying public release attempt {attempt}. {stage}: {error}", flush=True)
                sleep(max(0, min(12, deadline - monotonic())))
                continue

            summary.write(f"{site} · {sha}\n{receipt_body.rstrip()}\n")
            return
    raise SystemExit("Public release verification did not complete before the deadline")


if __name__ == "__main__":
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        verify(os.environ["SITE"], os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"],
               f"{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}", summary)

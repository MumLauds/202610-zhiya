"""Select PR validation jobs and check their results before authorizing a release."""

import json
import os
from pathlib import Path
import subprocess
import sys

FULL = frozenset({"backend", "frontend", "deploy", "staging", "browser"})
RELEASE = frozenset({"backend", "frontend", "deploy"})


def select(paths):
    if not paths:
        return FULL
    selected = set()
    for path in paths:
        if path in {"README.md", "infra/hk/README.md"} or (
            path.endswith(".md") and path.startswith((
                "docs/requirements/", "docs/standards/", "docs/production-readiness/",
            ))
        ):
            continue
        if path.startswith("frontend/"):
            selected.add("frontend")
            if not (path.startswith("frontend/tests/") or path.endswith(".test.js")):
                selected.add("browser")
            if path.startswith("frontend/vite.config.") or path in {
                "frontend/package.json", "frontend/package-lock.json", "frontend/.npmrc", "frontend/.dockerignore",
            }:
                selected.add("staging")
        elif path == "backend/pytest.ini" or path.startswith((
            "backend/tests/", "database/tests/", "qa/p6/co_reading_eval/",
        )):
            selected.add("backend")
        elif path in {"infra/staging/gate1_local_browser.py", "infra/staging/static_caret_browser.py"}:
            selected.update(("frontend", "browser"))
        elif path.startswith(("infra/hk/", "infra/staging/")):
            selected.update(("deploy", "staging"))
            if path in {"infra/staging/dialogue_cases.py", "infra/staging/natural_conversation_probe.py"}:
                selected.add("backend")
            if path in {
                "infra/hk/Caddyfile", "infra/hk/Web.Dockerfile", "infra/staging/Caddyfile", "infra/staging/seed.py",
            }:
                selected.update(("frontend", "browser"))
        else:
            # Runtime, database, seed data, workflows and unfamiliar paths need the full suite.
            return FULL
    return frozenset(selected)


def git(*args):
    return subprocess.check_output(["git", *args])


def changed_paths(event_file):
    pull_request = json.loads(event_file.read_text(encoding="utf-8"))["pull_request"]
    base = pull_request["base"]["sha"]
    head = pull_request["head"]["sha"]
    if git("show", "-s", "--format=%P", "HEAD").decode("ascii").split() != [base, head]:
        raise ValueError("Checkout does not match the PR's merge parents")
    # Treat renames as a removal plus an addition to check both paths.
    return git("diff", "--name-only", "--no-renames", "-z", base, "HEAD", "--").decode("utf-8").split("\0")[:-1]


def results_valid(needs):
    plan = needs["plan"]
    if plan["result"] != "success":
        return False
    outputs = plan["outputs"]
    if any(outputs.get(key) not in {"true", "false"} for key in FULL):
        return False
    chosen = {key for key in FULL if outputs[key] == "true"}
    if "browser" in chosen and "frontend" not in chosen:
        return False
    workers = {
        "backend": "backend" in chosen,
        "frontend": "frontend" in chosen,
        "integration": bool(chosen & {"deploy", "staging"}),
        "browser": "browser" in chosen,
    }
    return all(needs[job]["result"] == ("success" if run else "skipped") for job, run in workers.items())


def plan():
    event = os.environ["GITHUB_EVENT_NAME"]
    if event == "pull_request":
        try:
            paths = changed_paths(Path(os.environ["GITHUB_EVENT_PATH"]))
        except (KeyError, OSError, ValueError, subprocess.CalledProcessError):
            print("PR diff unavailable or does not match the checkout. Running the full suite.")
            paths = []
        selection = select(paths)
        if not selection:
            # Markdown permits trailing spaces for line breaks, and authors can use CRLF.
            subprocess.run(
                ["git", "-c", "core.whitespace=cr-at-eol,-blank-at-eol", "diff", "--check", "HEAD^1", "HEAD", "--"],
                check=True,
            )
    elif event == "workflow_dispatch" and os.environ["GITHUB_REF"] != "refs/heads/main":
        selection = FULL
    else:
        selection = RELEASE
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        for key in sorted(FULL):
            print(f"{key}={str(key in selection).lower()}", file=out)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        print("Validation: " + (", ".join(sorted(selection)) or "documentation diff check"), file=summary)


if __name__ == "__main__":
    if sys.argv[1] == "plan":
        plan()
    elif not results_valid(json.loads(os.environ["VALIDATION_RESULTS"])):
        raise SystemExit("Validation planning failed or a selected job did not succeed.")

"""Hong Kong host policy. The original deployment entry point stays installed."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
MIN_FREE = 4 * 1024**3
INITIAL_BUILD = 4 * 1024**3
REPO = "MumLauds/202610-zhiya"
SHA = re.compile(r"[0-9a-f]{40}\Z")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}\Z")
PREVIEW = re.compile(r"zhiya-pr([1-9][0-9]*)/(?:backend|web):([0-9a-f]{7,40})\Z")
RUN_ATTEMPT = re.compile(r"([0-9]+)-([0-9]+)\Z")
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


class GitHubVerificationError(OSError):
    pass


def output(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def recovery_pending():
    return any((ROOT / name).exists() for name in ("pending", "history-hold"))


def free_space(paths):
    return {path: shutil.disk_usage(path).free for path in paths}


def storage_paths():
    docker_root = Path(output("docker", "info", "--format", "{{.DockerRootDir}}"))
    if not docker_root.is_absolute() or not docker_root.is_dir():
        raise ValueError("Cannot identify the Docker storage directory")
    paths = [ROOT, docker_root]
    if Path("/var/lib/containerd").is_dir():
        paths.append(Path("/var/lib/containerd"))
    return list({path.stat().st_dev: str(path) for path in paths}.values())


def peak_history():
    path = ROOT / "build-peaks.json"
    if not path.exists():
        return {"completed": [], "failed": 0}
    history = json.loads(path.read_text())
    if (not isinstance(history["completed"], list) or len(history["completed"]) > 5
            or any(type(n) is not int or n < 0 for n in [*history["completed"], history["failed"]])):
        raise ValueError("Invalid build-peaks.json")
    return history


def check_space(cold, target):
    # Called inside deploy.sh's release lock, after recovery and the release gate.
    history = peak_history() if cold else {"completed": [], "failed": 0}
    budget = max(INITIAL_BUILD, history["failed"], *history["completed"]) if cold else 0
    required = MIN_FREE + budget
    paths = storage_paths()
    space = free_space(paths)
    if min(space.values()) < required:
        try:
            retire_locked(target)
        except Exception as error:
            print(f"Verified retirement unavailable: {error}", file=sys.stderr)
        space = free_space(paths)
    print(f"Release storage: available {min(space.values()) // 2**20} MiB, "
          f"build allowance {budget // 2**20} MiB, reserve {MIN_FREE // 2**20} MiB", file=sys.stderr)
    if min(space.values()) < required:
        raise RuntimeError("Insufficient release storage after verified retirement")
    return space


def sample_build(start, stream):
    # The writer closes on build failure as well as success. This process inherits
    # the release lock, so even a failed build records its peak before the next one.
    import select
    peak = 0
    while True:
        current = free_space(start)
        peak = max(peak, *(start[p] - current[p] for p in start))
        if select.select([stream], [], [], 0.5)[0]:
            completed = stream.readline() == b"complete\n"
            current = free_space(start)
            peak = max(peak, *(start[p] - current[p] for p in start))
            break
    history = peak_history()
    if completed:
        history["completed"] = (history["completed"] + [peak])[-5:]
        history["failed"] = 0
    else:
        history["failed"] = max(history["failed"], peak)
    tmp = ROOT / "build-peaks.tmp"
    tmp.write_text(json.dumps(history))
    tmp.replace(ROOT / "build-peaks.json")
    print(f"Cold build sampled peak {peak // 2**20} MiB, completed={completed}", file=sys.stderr)


def preflight():
    if recovery_pending():
        return 0
    paths = storage_paths()
    free = min(free_space(paths).values())
    if free >= MIN_FREE:
        print(f"Release disk check passed: {free // 2**20} MiB free (minimum 4096 MiB)")
        return 0

    sha = output("git", "ls-remote", "--exit-code", f"https://github.com/{REPO}.git", "refs/heads/main").split()[0]
    run = output(sys.executable, str(ROOT / "gate.py"), sha)
    if run:
        retire(sha)
        if min(free_space(paths).values()) < MIN_FREE:
            print(f"Release {run} blocked: need 4096 MiB after verified retirement", file=sys.stderr)
            return 1
    return 0


def read_json(url):
    request = Request(url, headers={"User-Agent": "zhiya-release-storage", "Cache-Control": "no-cache"})
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        raise GitHubVerificationError from exc


def skip_retirement(reason):
    print(f"Skip retirement: {reason}", file=sys.stderr, flush=True)


def read_local_receipt(domain, run):
    if (len(domain) > 253 or not all(HOST_LABEL.fullmatch(label) for label in domain.split("."))
            or not RUN_ATTEMPT.fullmatch(run)):
        skip_retirement("invalid local receipt target")
        return None
    url = f"https://{domain}/_deployment/current.json?run={run}"
    try:
        response = subprocess.run(
            ["/usr/bin/curl", "--disable", "--noproxy", "*", "--fail", "--silent", "--show-error",
             "--connect-timeout", "3", "--max-time", "8", "--resolve", f"{domain}:443:127.0.0.1", url],
            check=True, capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        receipt = json.loads(response.stdout)
    except subprocess.CalledProcessError as exc:
        if exc.returncode in (51, 60, 77):
            skip_retirement("local receipt TLS verification failed")
        else:
            skip_retirement(f"local Caddy receipt unavailable (curl exit {exc.returncode})")
        return None
    except (OSError, subprocess.TimeoutExpired):
        skip_retirement("local Caddy receipt unavailable")
        return None
    except ValueError:
        skip_retirement("invalid local receipt JSON")
        return None
    if not isinstance(receipt, dict):
        skip_retirement("invalid local receipt JSON")
        return None
    return receipt


def retirement_candidates(state, committed, tags, protected):
    for path in sorted((ROOT / "releases").glob("*/images")):
        sha = path.parent.name
        if not SHA.fullmatch(sha) or sha in (state["revision"], state["previous"]) or path.stat().st_mtime_ns >= committed:
            continue
        image_ids = path.read_text(encoding="utf-8").split()
        if len(image_ids) != 2 or not all(IMAGE.fullmatch(image) for image in image_ids):
            continue
        for image, component in zip(image_ids, ("api", "web")):
            tag = f"zhiya-{component}:main-{sha}"
            if image not in protected and tags.get(image) == {tag}:
                yield tag


def rollback_images(state, release):
    previous = state["previous"]
    if previous != state["revision"]:
        return (ROOT / "releases" / previous / "images").read_text().split()
    # A new attempt can deploy the same commit again. Use the saved pre-switch
    # IDs, never an image tag or the directory's modification time.
    limit = tuple(map(int, state["run"].split("-")))
    attempts = []
    for file in release.glob("attempt-*"):
        m = re.fullmatch(r"attempt-([0-9]+)-([0-9]+)", file.name)
        if m and tuple(map(int, m.groups())) <= limit:
            attempts.append((tuple(map(int, m.groups())), file))
    for _, file in sorted(attempts, reverse=True):
        saved = file.read_text().splitlines()
        if saved == ["backup-started"]:
            continue
        if len(saved) != 4 or not SHA.fullmatch(saved[3]) or not all(IMAGE.fullmatch(i) for i in saved[1:3]):
            raise ValueError(f"Incomplete rollback evidence: {file.name}")
        if saved[3] != previous:
            if (ROOT / "releases" / saved[3] / "images").read_text().split() != saved[1:3]:
                raise ValueError("Rollback image manifest mismatch")
            return saved[1:3]
    raise ValueError("No distinct rollback version is recorded")


def read_pins(policy):
    keep = json.loads(policy.read_text())
    if not isinstance(keep, dict):
        raise ValueError("Invalid preview-retention.json")
    for pr, pins in keep.items():
        if (not re.fullmatch(r"[1-9][0-9]*", pr) or not isinstance(pins, list)
                or not all(isinstance(pin, str) and re.fullmatch(r"[a-f0-9]{7,40}", pin) for pin in pins)):
            raise ValueError("Invalid preview-retention.json")
    return keep


def preview_candidates(tags, protected):
    policy = ROOT / "preview-retention.json"
    if not policy.is_file():
        return []
    keep = read_pins(policy)
    path = ROOT / "preview-first-seen.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    now = int(time.time())
    cutoff = now - 7 * 86400
    seen, eligible = {}, {}
    for image, aliases in tags.items():
        if len(aliases) != 1:
            continue
        tag, = aliases
        match = PREVIEW.fullmatch(tag)
        if not match or match[1] not in keep or not IMAGE.fullmatch(image):
            continue
        key = f"{tag}@{image}"
        first = seen[key] = old.get(key, now)
        if type(first) is not int or first <= 0:
            raise ValueError("Invalid preview first-seen timestamp")
        if image in protected or first > cutoff or any(
                pin.startswith(match[2]) or match[2].startswith(pin) for pin in keep[match[1]]):
            continue
        eligible.setdefault(match[1], []).append((tag, image, match[2]))
    if seen != old:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(seen, sort_keys=True))
        tmp.replace(path)
    candidates = []
    for pr, batch in eligible.items():
        pull = read_json(f"https://api.github.com/repos/{REPO}/pulls/{pr}")
        merged = pull.get("merged_at")
        if (pull["base"]["repo"]["full_name"] == REPO and pull["number"] == int(pr)
                and pull["state"] == "closed" and merged
                and datetime.fromisoformat(merged.replace("Z", "+00:00")).timestamp() <= cutoff):
            for tag, image, prefix in batch:
                revision = output("docker", "image", "inspect", "-f",
                                  '{{index .Config.Labels "org.opencontainers.image.revision"}}', image)
                if not SHA.fullmatch(revision) or not revision.startswith(prefix):
                    continue
                pulls = read_json(f"https://api.github.com/repos/{REPO}/commits/{revision}/pulls?per_page=100")
                if any(p["number"] == int(pr) and p["base"]["repo"]["full_name"] == REPO for p in pulls):
                    candidates.append(tag)
    return candidates


def retire(target=None):
    import fcntl

    with (ROOT / "release.lock").open("rb+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        retire_locked(target)


def retire_locked(target=None):
    if recovery_pending():
        return
    last_success = ROOT / "last-success.json"
    public = ROOT / "public" / "current.json"
    if not last_success.is_file() or not public.is_file():
        return
    contents = last_success.read_bytes()
    if public.read_bytes() != contents:
        return
    state = json.loads(contents)
    sha, previous = state["revision"], state["previous"]
    if not SHA.fullmatch(sha) or not SHA.fullmatch(previous):
        return
    run = RUN_ATTEMPT.fullmatch(state["run"])
    if run is None:
        return
    current = ROOT / "releases" / sha / "current.json"
    if current.read_bytes() != contents:
        return

    previous_ids = rollback_images(state, current.parent)
    current_ids = [state["backend"], state["web"]]
    if len(previous_ids) != 2 or not all(IMAGE.fullmatch(image) for image in current_ids + previous_ids):
        return
    tags = {}
    for row in output("docker", "image", "ls", "--no-trunc", "--format", "{{.ID}} {{.Repository}}:{{.Tag}}").splitlines():
        image, tag = row.split()
        tags.setdefault(image, set()).add(tag)
    if not set(current_ids + previous_ids) <= tags.keys():
        return
    containers = output("docker", "ps", "-aq").split()
    referenced = set(output("docker", "container", "inspect", "--format", "{{.Image}}", *containers).split()) if containers else set()
    if not set(current_ids) <= referenced:
        return
    protected = referenced | set(current_ids + previous_ids)
    if target is not None:
        if not SHA.fullmatch(target):
            raise ValueError("Invalid release target")
        target_manifest = ROOT / "releases" / target / "images"
        if target_manifest.exists():
            protected.update(target_manifest.read_text().split())
    candidates = list(retirement_candidates(state, current.stat().st_mtime_ns, tags, protected))
    # Even an old release attempt may reference a preview ID. Keep that rollback path.
    recorded = set()
    for pattern in ("*/images", "*/attempt-*"):
        for record in (ROOT / "releases").glob(pattern):
            recorded.update(value for value in record.read_text().split() if IMAGE.fullmatch(value))
    try:
        candidates.extend(preview_candidates(tags, protected | recorded))
    except (GitHubVerificationError, KeyError, TypeError):
        skip_retirement("GitHub preview verification unavailable")
        return
    if not candidates:
        return

    project = os.environ["COMPOSE_PROJECT_NAME"]
    running = output("docker", "container", "inspect", "--format", "{{.State.Running}} {{.Image}}",
                     f"{project}-backend-1", f"{project}-web-1").splitlines()
    if running != [f"true {image}" for image in current_ids]:
        return
    actions = f"https://api.github.com/repos/{REPO}/actions/runs/{run[1]}/attempts/{run[2]}"
    try:
        attempt = read_json(actions)
        if (attempt["head_sha"], attempt["head_branch"], attempt["path"], attempt["conclusion"]) != (
            sha, "main", ".github/workflows/deploy-hk.yml", "success"
        ):
            return
        jobs = read_json(f"{actions}/jobs")["jobs"]
        passed = {job["name"] for job in jobs if job["conclusion"] == "success"}
    except (GitHubVerificationError, KeyError, TypeError):
        skip_retirement("GitHub Actions verification unavailable")
        return
    if not {"Validate release", "Verify Hong Kong release"} <= passed:
        return
    receipt = read_local_receipt(os.environ.get("ZHIYA_DOMAIN", ""), state["run"])
    if receipt is None:
        return
    if receipt != state:
        skip_retirement("local receipt mismatch")
        return
    print(f"Local release receipt verified: revision={sha} run={state['run']}", file=sys.stderr, flush=True)
    for tag in candidates:
        info = json.loads(output("docker", "image", "inspect", "-f", "{{json .}}", tag))
        image = info["Id"]
        if (tags.get(image) != {tag} or info["RepoTags"] != [tag] or image in protected
                or (PREVIEW.fullmatch(tag) and image in recorded)):
            raise ValueError(f"Image reference changed before retirement: {tag}")
        output("docker", "image", "rm", "--no-prune", tag)
        print(f"Retired image {tag}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["preflight"]:
        sys.exit(preflight())
    elif sys.argv[1:] == ["retire"]:
        retire()
    elif len(sys.argv) == 3 and sys.argv[1] in ("before-build", "before-cutover") and SHA.fullmatch(sys.argv[2]):
        print(json.dumps(check_space(sys.argv[1] == "before-build", sys.argv[2])))
    elif len(sys.argv) == 3 and sys.argv[1] == "sample":
        sample_build(json.loads(sys.argv[2]), sys.stdin.buffer)
    else:
        sys.exit("Expected preflight, retire, before-build, before-cutover or sample")

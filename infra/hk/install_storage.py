"""Install the reviewed HK host files while the deploy timer and service are idle."""
import fcntl
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from runpy import run_path


DROP_IN = "30-release-storage.conf"


def replace_file(dst, data, mode):
    with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_bytes(data)
        tmp.chmod(mode)
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)


def install(source, root, unit_dir, systemctl):
    policy = run_path(str(source / "release-storage.py"))
    read_pins = policy["read_pins"]
    with (root / "release.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for unit in ("zhiya-deploy.timer", "zhiya-deploy.service"):
            if systemctl("show", "-p", "ActiveState", "--value", unit) != "inactive":
                raise RuntimeError(f"{unit} must be inactive")
        if any((root / name).exists() for name in ("pending", "history-hold")):
            raise RuntimeError("Resolve release recovery before installing")
        pins = read_pins(source / "preview-retention.json")
        local = root / "preview-retention.json"
        if local.is_symlink():
            raise ValueError("Refusing symlink for site pins")
        if local.exists():
            for pr, values in read_pins(local).items():
                pins[pr] = sorted(set(pins.get(pr, [])) | set(values))
        files = {}
        for name in ("deploy.sh", "backup.py", "release-storage.py", DROP_IN):
            dest = unit_dir / name if name == DROP_IN else root / name
            files[dest] = ((source / name).read_bytes(), 0o750 if name == "deploy.sh" else 0o644)
        files[local] = ((json.dumps(pins, indent=2, sort_keys=True) + "\n").encode(), 0o644)
        subprocess.run(["bash", "-n", str(source / "deploy.sh")], check=True)
        for name in ("backup.py", "release-storage.py"):
            compile(files[root / name][0], name, "exec")
        unit_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
        backup = Path(tempfile.mkdtemp(prefix=".storage-install-", dir=root))
        print("Host policy backup:", backup, flush=True)
        for dst in files:
            if dst.is_symlink():
                raise ValueError(f"Refusing symlink: {dst}")
            if dst.exists():
                shutil.copy2(dst, backup / dst.name)
        changed = []
        try:
            for dst, (data, mode) in files.items():
                replace_file(dst, data, mode)
                changed.append(dst)
                if dst.read_bytes() != data:
                    raise RuntimeError(f"Installed content mismatch: {dst}")
            systemctl("daemon-reload")
        except BaseException:
            for dst in reversed(changed):
                old = backup / dst.name
                if old.exists():
                    replace_file(dst, old.read_bytes(), old.stat().st_mode & 0o7777)
                else:
                    dst.unlink()
            systemctl("daemon-reload")
            raise


if __name__ == "__main__":
    def systemctl(*args):
        return subprocess.check_output(["systemctl", *args], text=True).strip()

    install(Path(__file__).resolve().parent, Path("/opt/zhiya-release"),
            Path("/etc/systemd/system/zhiya-deploy.service.d"), systemctl)

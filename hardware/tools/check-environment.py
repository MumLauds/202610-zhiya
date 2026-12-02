"""Inspect the local hardware toolchain and board visibility without changing settings."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

HARDWARE = Path(__file__).resolve().parents[1]
WINDOWS_INVENTORY = r"""
$ports = @()
$usb = @()
$lan = @()
$errors = @()
try {
    $devices = @(Get-PnpDevice -PresentOnly -ErrorAction Stop)
    foreach ($device in $devices) {
        $identifier = [regex]::Match($device.InstanceId, '(?i)VID_[0-9A-F]{4}&PID_[0-9A-F]{4}').Value
        $port = [regex]::Match($device.FriendlyName, '(?i)\bCOM\d+\b').Value
        if ($identifier) { $usb += $identifier.ToUpperInvariant() }
        if ($device.Class -eq 'Ports' -and $port) {
            $ports += @{port=$port.ToUpperInvariant(); usb_id=$identifier.ToUpperInvariant()}
        }
    }
} catch { $errors += 'Plug and Play inventory unavailable' }
try {
    $lan = @(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred -ErrorAction Stop |
        Select-Object -ExpandProperty IPAddress)
} catch { $errors += 'IPv4 interface inventory unavailable' }
@{ports=@($ports); usb=@($usb | Sort-Object -Unique); lan=@($lan); errors=@($errors)} |
    ConvertTo-Json -Depth 4 -Compress
"""


def run(command, env=None):
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=25, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 0:
        return result.stdout.strip()
    return None


def check_version(rows, name, command, pattern, accepted, advice, env=None):
    output = run(command, env) if command[0] else None
    version = re.search(pattern, output, re.M) if output else None
    ok = version and accepted(version[1])
    rows.append({"check": name, "status": "PASS" if ok else "BLOCKED",
                 "detail": version[1] if version else "Executable or version unavailable",
                 "advice": "" if ok else advice})


def executable(argument):
    return shutil.which(argument)


def check_host_inventory(rows):
    if os.name != "nt":
        rows.append({"check": "Windows hardware inventory", "status": "SKIP",
                     "detail": "Windows only", "advice": "Repeat on the board's Windows host"})
        return
    shell = executable("powershell.exe")
    output = run([shell, "-NoProfile", "-NonInteractive", "-Command", WINDOWS_INVENTORY]) if shell else None
    if not output:
        rows.append({"check": "Windows hardware inventory", "status": "WARN",
                     "detail": "Inventory unavailable", "advice": "Inspect Device Manager and ipconfig"})
        return
    inventory = json.loads(output)
    lan = []
    for value in inventory["lan"]:
        address = ipaddress.IPv4Address(value)
        if not (address.is_link_local or address.is_loopback or address.is_unspecified):
            lan.append(str(address))
    checks = (
        ("Serial ports", inventory["ports"], "Ports from Plug and Play; availability for exclusive open is untested",
         "Attach the board with a USB data cable and inspect Device Manager"),
        ("USB VID/PID", inventory["usb"], "Present USB device identifiers", "Inspect the board cable or drivers"),
        ("LAN IPv4", sorted(set(lan)), "Preferred interface addresses", "Join the intended demo network"),
    )
    for name, values, detail, advice in checks:
        rows.append({"check": name, "status": "PASS" if values else "WARN", "detail": detail, "values": values,
                     "advice": "" if values and not inventory["errors"] else advice})
    for error in inventory["errors"]:
        rows.append({"check": "Windows hardware inventory", "status": "WARN", "detail": error,
                     "advice": "Inspect Device Manager and ipconfig"})


def check_paths(rows, args):
    version = args.lvgl / "lv_version.h"
    valid = False
    if version.is_file() and (args.lvgl / "src/lvgl_private.h").is_file():
        text = version.read_text(encoding="utf-8")
        valid = all(re.search(rf"^#define LVGL_VERSION_{key}\s+{number}\b", text, re.M)
                    for key, number in (("MAJOR", 9), ("MINOR", 2), ("PATCH", 0)))
    rows.append({"check": "LVGL managed component", "status": "PASS" if valid else "BLOCKED",
                 "detail": str(args.lvgl),
                 "advice": "" if valid else "Pass --lvgl pointing to the locked LVGL 9.2.0 source"})
    requested = args.build_root.resolve()
    ancestor = next((path for path in (requested, *requested.parents) if path.is_dir()), None)
    if ancestor:
        free = shutil.disk_usage(ancestor).free
        ok = (not requested.exists() or requested.is_dir()) and os.access(ancestor, os.W_OK)
        sufficient = free >= args.min_free_gib * 1024 ** 3
        ascii_path = str(requested).isascii()
        status = "BLOCKED" if not (ok and sufficient) else "PASS" if ascii_path else "WARN"
        rows.append({"check": "Build directory and space", "status": status,
                     "detail": str(requested), "exists": requested.is_dir(), "free_bytes": free,
                     "advice": "" if status == "PASS" else
                     f"Choose a short ASCII directory with write access and {args.min_free_gib:g} GiB free"})
    else:
        rows.append({"check": "Build directory and space", "status": "BLOCKED", "detail": str(requested),
                     "advice": "Choose a directory on an accessible drive"})


def report(out, rows):
    out.mkdir(parents=True, exist_ok=False)
    counts = {name: sum(row["status"] == name for row in rows) for name in ("PASS", "BLOCKED", "WARN", "SKIP")}
    (out / "environment.json").write_text(json.dumps({"summary": counts, "checks": rows}, indent=2) + "\n",
                                          encoding="utf-8")
    lines = ["# Hardware environment", "", ", ".join(f"{key} {value}" for key, value in counts.items()),
             "", "| Check | Status | Detail | Suggested action |", "| --- | --- | --- | --- |"]
    for row in rows:
        detail = row["detail"]
        if "values" in row:
            detail += " " + json.dumps(row["values"], ensure_ascii=False)
        if "free_bytes" in row:
            detail += f" ({row['free_bytes'] / 1024**3:.2f} GiB free)"
        lines.append("| " + " | ".join(str(value).replace("|", r"\|").replace("\n", " ")
                     for value in (row["check"], row["status"], detail, row["advice"])) + " |")
    (out / "environment.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build-root", type=Path, required=True)
    parser.add_argument("--min-free-gib", type=float, default=2)
    parser.add_argument("--idf", type=Path, default=os.environ.get("IDF_PATH"))
    parser.add_argument("--lvgl", type=Path, default=HARDWARE / "firmware/managed_components/lvgl__lvgl")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--idf-tools", type=Path, help="Existing ESP-IDF tools directory")
    parser.add_argument("--idf-python-env", type=Path, help="Existing ESP-IDF Python environment")
    parser.add_argument("--xtensa", default="xtensa-esp32s3-elf-gcc")
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--ninja", default="ninja")
    parser.add_argument("--git", default="git")
    args = parser.parse_args()
    if not 0 < args.min_free_gib < float("inf"):
        parser.error("--min-free-gib must be positive")
    rows = [{"check": "Windows", "status": "PASS" if os.name == "nt" else "WARN",
             "detail": f"{platform.system()} {platform.release()} {platform.machine()}",
             "advice": "" if os.name == "nt" else "Use Windows for the course board handoff"}]
    python = executable(args.python)
    check_version(rows, "Python", [python, "--version"], r"^Python (\d+\.\d+\.\d+)",
                  lambda value: tuple(map(int, value.split(".")[:2])) >= (3, 10),
                  "Use Python 3.10 or later, and activate the ESP-IDF environment")
    if args.idf:
        args.idf = args.idf.resolve()
        env = {**os.environ, "IDF_PATH": str(args.idf)}
        for key, path in (("IDF_TOOLS_PATH", args.idf_tools), ("IDF_PYTHON_ENV_PATH", args.idf_python_env)):
            if path:
                env[key] = str(path.resolve())
        check_version(rows, "ESP-IDF", [python, str(args.idf / "tools/idf.py"), "--version"],
                      r"^ESP-IDF (v\d+\.\d+\.\d+)\s*$", lambda value: value == "v5.5.5",
                      "Activate ESP-IDF v5.5.5 and pass its Python with --python", env)
    else:
        rows.append({"check": "ESP-IDF", "status": "BLOCKED", "detail": "SDK path unavailable",
                     "advice": "Activate ESP-IDF v5.5.5 or pass --idf and --python"})
    check_version(rows, "Xtensa ESP32-S3 GCC", [executable(args.xtensa), "-dumpfullversion"],
                  r"^(\d+\.\d+\.\d+)", lambda value: value == "14.2.0",
                  "Activate the Xtensa compiler from ESP-IDF v5.5.5")
    check_version(rows, "CMake", [executable(args.cmake), "--version"], r"^cmake version (\d+\.\d+\.\d+)",
                  lambda value: tuple(map(int, value.split(".")[:2])) >= (3, 22),
                  "Use CMake 3.22 or later")
    check_version(rows, "Ninja", [executable(args.ninja), "--version"], r"^(\d+\.\d+(?:\.\d+)?)",
                  lambda value: tuple(map(int, value.split(".")[:2])) >= (1, 10),
                  "Use Ninja 1.10 or later")
    check_version(rows, "Git", [executable(args.git), "--version"], r"^git version ([0-9][\w.-]+)",
                  bool, "Install Git for Windows if unavailable")
    check_paths(rows, args)
    check_host_inventory(rows)
    counts = report(args.out, rows)
    print(", ".join(f"{key} {value}" for key, value in counts.items()))
    return 2 if counts["BLOCKED"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

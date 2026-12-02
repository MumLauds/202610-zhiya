"""Run the registered hardware host regressions and record one result per entry."""
import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
LVGL = Path("hardware/firmware/managed_components/lvgl__lvgl")
H09 = Path("hardware/tests/contract/device-draft/validate_examples.py")


@dataclass(frozen=True)
class Test:
    name: str
    module: str
    script: str
    needs: tuple[str, ...] = ()
    options: tuple[str, ...] = ()
    quick: bool = False


TESTS = (
    Test("assets-unit", "assets", "tests/assets/test_assets.py", ("PIL",), quick=True),
    Test("pages-unit", "assets", "tests/assets/test_page_assets.py", ("PIL",)),
    Test("covers", "assets", "tools/validate_assets.py", ("PIL",)),
    Test("pages", "assets", "tools/validate_page_assets.py", ("PIL",)),
    Test("mock", "h05", "tests/mock/test_mock.py", quick=True),
    Test("touch", "h02", "tests/board/test_touch.py", ("cc", "lvgl", "layout", "jobs")),
    Test("reader", "h06", "tests/reader/test_reader.py", ("cc", "lvgl", "layout", "jobs", "PIL")),
    Test("reader-combined", "h06", "tests/reader/test_reader.py",
         ("cc", "lvgl", "layout", "jobs", "PIL"), ("--combined",)),
    Test("audio", "h07", "tests/audio/test_audio.py", ("cc",), quick=True),
    Test("network", "h08", "tests/network/test_network.py", ("cc", "idf-http", "cryptography")),
    Test("device-contract", "h09", str(H09)),
    Test("device-session", "h11", "tests/session/test_session.py", ("cc", "idf-session")),
    Test("media-core", "h12", "tests/media/test_media.py", ("cc", "lvgl", "PIL")),
    Test("media-https", "h12", "tests/media/test_media_https.py", ("cc", "cryptography", "PIL")),
    Test("voice-session", "h13", "tests/voice_session/test_voice_session.py", ("cc",), quick=True),
    Test("voice-audio", "h13", "tests/voice_session/test_voice_audio.py", ("cc",), quick=True),
    Test("build-modes", "modes", "tests/integration/test_modes.py", ("cmake",), quick=True),
    Test("boot", "integration", "tests/integration/test_boot.py", ("cc",), quick=True),
    Test("demo", "integration", "tests/integration/test_demo.py", ("cc",), quick=True),
    Test("product-audio", "integration", "tests/product_ui/test_audio_adapter.py", ("cc",)),
    Test("delivery-tools", "h14", "", quick=True),
)


def lvgl_ready(path):
    header = path / "lv_version.h"
    if not header.is_file() or not (path / "src/indev/lv_indev.c").is_file():
        return False
    source = header.read_text(encoding="utf-8")
    return all(re.search(rf"^#define LVGL_VERSION_{key}\s+{value}\b", source, re.M)
               for key, value in (("MAJOR", 9), ("MINOR", 2), ("PATCH", 0)))


def idf_ready(path, suffixes):
    if path is None or not all((path / name).is_file() for name in suffixes):
        return False
    cmake = path / "tools/cmake/version.cmake"
    if not cmake.is_file():
        return False
    version = cmake.read_text(encoding="utf-8")
    return all(re.search(rf"set\(\s*IDF_VERSION_{key}\s+{value}\s*\)", version)
               for key, value in (("MAJOR", 5), ("MINOR", 5), ("PATCH", 5)))


def layout_for_lvgl(lvgl, stack):
    """Supply the layout expected by the legacy tests in a disposable directory."""
    if lvgl == (ROOT / LVGL).resolve():
        return ROOT
    root = Path(stack.enter_context(TemporaryDirectory(prefix="zhiya-host-")))
    for part in ("hardware/tests/board", "hardware/tests/reader", "hardware/tools",
                 "hardware/firmware/components/board_4_3c", "hardware/firmware/components/reader_core",
                 "hardware/firmware/main", "hardware/assets", "hardware/mock"):
        shutil.copytree(ROOT / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(lvgl, root / LVGL, ignore=shutil.ignore_patterns(".git"))
    return root


def plan(test, args, available, layout):
    command = [sys.executable, "-B"]
    cwd = ROOT
    if test.name == "device-contract":
        cwd = args.h09_root or ROOT
        script = cwd / H09
        if not script.is_file():
            return command + [str(script)], cwd, "Pass --h09-root for the approved H09 contract checkout"
    elif test.name == "delivery-tools":
        directory = ROOT / "hardware/tests/delivery"
        command += ["-m", "unittest", "discover", "-v", "-s", str(directory)]
        if not any(directory.glob("test_*.py")):
            return command, cwd, "No delivery regressions are present"
        return command, cwd, ""
    else:
        if "layout" in test.needs and layout:
            cwd = layout
        script = cwd / "hardware" / test.script
    command.append(str(script))
    command.extend(test.options)
    compiler = args.module_cc.get(test.module, args.cc)
    for name in ("cc", "cmake", "jobs"):
        if name in test.needs:
            command.extend((f"--{name}", str(compiler if name == "cc" else getattr(args, name))))
    if any(name.startswith("idf-") for name in test.needs) and args.idf:
        command.extend(("--idf", str(args.idf)))
    if test.name == "media-core":
        command.extend(("--lvgl", str(args.lvgl)))
    missing = [name for name in test.needs if name in available and not available[name]]
    if "cc" in test.needs and not shutil.which(compiler):
        missing.append("host GCC")
    if "layout" in test.needs and not layout and not missing:
        missing.append("temporary LVGL layout")
    if not script.is_file():
        missing.append("test entry")
    return command, cwd, f"Missing or incompatible: {', '.join(missing)}" if missing else ""


def run(test, command, cwd, reason, out, timeout):
    log = out / f"{test.name}.log"
    status = "BLOCKED"
    code = None
    started = monotonic()
    if not reason:
        try:
            with log.open("wb") as stream:
                result = subprocess.run(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                                        timeout=timeout, env={**os.environ, "PYTHONUTF8": "1"})
            code = result.returncode
            status = "PASS" if code == 0 else "FAIL"
        except subprocess.TimeoutExpired:
            status, reason = "FAIL", f"Exceeded host timeout of {timeout}s"
        except OSError as error:
            reason = f"Could not start test: {error}"
    if test.name == "delivery-tools" and reason == "No delivery regressions are present":
        status = "SKIP"
    print(f"{status:7} {test.name:20} {shlex.join(command)}", flush=True)
    return dict(name=test.name, module=test.module, status=status, command=command, cwd=str(cwd),
                elapsed_seconds=round(monotonic() - started, 3), exit_code=code, reason=reason,
                log=log.name if log.is_file() else None)


def commit_at(root):
    try:
        git = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=root, capture_output=True,
                             text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return git.stdout.strip() if git.returncode == 0 else None


def report(out, args, results):
    counts = Counter(row["status"] for row in results)
    summary = {status: counts[status] for status in ("PASS", "FAIL", "SKIP", "BLOCKED")}
    (out / "test-report.json").write_text(json.dumps(dict(profile=args.profile, summary=summary,
                                                          commit=commit_at(ROOT),
                                                          h09_commit=commit_at(args.h09_root or ROOT)
                                                          if any(row["name"] == "device-contract" and
                                                                 row["exit_code"] is not None for row in results) else None,
                                                          results=results), indent=2) + "\n", encoding="utf-8")
    lines = ["# Hardware host regression", "", ", ".join(f"{name} {count}" for name, count in summary.items()),
             "", "| Entry | Status | Seconds | Exit | Command | Evidence |",
             "| --- | --- | ---: | ---: | --- | --- |"]
    for row in results:
        command = shlex.join(row["command"]).replace("|", r"\|").replace(chr(96), "&#96;")
        evidence = f"[log]({row['log']})" if row["log"] else row["reason"].replace("|", r"\|")
        code = row["exit_code"] if row["exit_code"] is not None else "—"
        lines.append(f"| {row['name']} | {row['status']} | {row['elapsed_seconds']} | {code} | "
                     f"<code>{command}</code> | {evidence} |")
    (out / "test-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if counts["FAIL"] else 2 if counts["BLOCKED"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("quick", "full"), default="quick")
    parser.add_argument("--module", action="append", choices=sorted({test.module for test in TESTS}))
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--module-cc", action="append", default=[], metavar="MODULE=GCC",
                        help="Override the host compiler for a module")
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--idf", type=Path, default=os.environ.get("IDF_PATH"))
    parser.add_argument("--lvgl", type=Path, default=ROOT / LVGL)
    parser.add_argument("--h09-root", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=300, help="Per-entry timeout, in seconds")
    parser.add_argument("--out", type=Path, help="New directory for logs and reports")
    args = parser.parse_args()
    tests = [test for test in TESTS if (test.module in args.module if args.module
                                       else args.profile == "full" or test.quick)]
    if args.list:
        for test in tests:
            print(f"{test.module:12} {test.name:20} {test.script or 'unittest discover hardware/tests/delivery'}")
        return 0
    if args.out is None or args.jobs < 1 or args.timeout < 1:
        parser.error("Provide --out and positive --jobs and --timeout values")
    for name in ("idf", "lvgl", "h09_root"):
        path = getattr(args, name)
        if path is not None:
            setattr(args, name, path.resolve())
    for name in ("cc", "cmake"):
        resolved = shutil.which(getattr(args, name))
        if resolved:
            setattr(args, name, str(Path(resolved).resolve()))
    overrides = {}
    for setting in args.module_cc:
        module, separator, compiler = setting.partition("=")
        if not separator or module not in {test.module for test in TESTS if "cc" in test.needs} or not compiler:
            parser.error("Use --module-cc MODULE=GCC for a module with C tests")
        if module in overrides:
            parser.error(f"Duplicate compiler override for {module}")
        overrides[module] = shutil.which(compiler) or compiler
    args.module_cc = overrides
    args.out.mkdir(parents=True, exist_ok=False)
    available = {
        "cmake": bool(shutil.which(args.cmake)),
        "PIL": importlib.util.find_spec("PIL") is not None,
        "cryptography": importlib.util.find_spec("cryptography") is not None,
        "lvgl": lvgl_ready(args.lvgl),
        "idf-http": idf_ready(args.idf, ("components/json/cJSON/cJSON.c", "components/http_parser/http_parser.c")),
        "idf-session": idf_ready(args.idf, ("components/json/cJSON/cJSON.c",
                                           "components/mbedtls/mbedtls/library/sha256.c",
                                           "components/mbedtls/mbedtls/library/platform_util.c")),
    }
    with ExitStack() as stack:
        layout = None
        if available["lvgl"] and any("layout" in test.needs and
                                     shutil.which(args.module_cc.get(test.module, args.cc)) for test in tests):
            try:
                layout = layout_for_lvgl(args.lvgl, stack)
            except OSError as error:
                print(f"Temporary LVGL layout unavailable: {error}", file=sys.stderr)
        results = [run(test, *plan(test, args, available, layout), args.out, args.timeout) for test in tests]
    return report(args.out, args, results)


if __name__ == "__main__":
    raise SystemExit(main())

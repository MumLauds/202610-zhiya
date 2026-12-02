"""Compile and run the isolated C H11-PRE scenarios with the pinned IDF libraries."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
COMPONENTS = HERE.parents[1] / "firmware/components"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--idf", type=Path, default=os.environ.get("IDF_PATH"))
    args = parser.parse_args()
    if not args.idf:
        parser.error("Pass the ESP-IDF v5.5.5 directory")
    idf = args.idf / "components"
    cjson = idf / "json/cJSON"
    mbed = idf / "mbedtls/mbedtls"
    session = COMPONENTS / "device_session"
    api = COMPONENTS / "device_api"
    with tempfile.TemporaryDirectory(prefix="zhiya-h11-") as path:
        work = Path(path)
        (work / "sha_config.h").write_text("#define MBEDTLS_SHA256_C\n#define MBEDTLS_PLATFORM_C\n", encoding="ascii")
        exe = work / "session_test.exe"
        subprocess.run([
            args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1", "-finput-charset=UTF-8",
            '-DMBEDTLS_CONFIG_FILE="sha_config.h"',
            *[f"-I{include}" for include in (work, cjson, mbed / "include", mbed / "library",
                                            session / "include", api / "include")],
            str(cjson / "cJSON.c"), str(mbed / "library/sha256.c"), str(mbed / "library/platform_util.c"),
            str(api / "dto.c"), str(session / "assignment.c"), str(session / "pairing.c"),
            str(session / "session.c"), str(HERE / "session_test.c"), "-o", str(exe),
        ], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
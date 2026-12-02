"""Record a verified ESP-IDF build, create its delivery bundle, or verify a copy."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import sys
from tempfile import TemporaryDirectory

PROJECTS = {
    **dict.fromkeys(("H02", "H06_SINGLE", "H06_THREE", "H07", "DEMO_COMBINED",
                     "DEMO_PRODUCT_UI", "DEMO_H12_MEDIA", "H11_INT"), "zhiya_hardware"),
    "H08_DIAG": "zhiya_h08",
    "H11_PRE": "zhiya_h11_pre",
}
CA_MODES = {"H08_DIAG", "DEMO_COMBINED", "DEMO_PRODUCT_UI", "DEMO_H12_MEDIA", "H11_INT"}
BOOT = "bootloader/bootloader.bin"
TABLE = "partition_table/partition-table.bin"
RECEIPT = "build-receipt.json"
MANIFEST = "manifest.json"
FLASH_SIZE = 16 * 1024 * 1024
TABLE_OFFSET = 0x8000
TABLE_LIMIT = 0x1000
SECRET = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\r\n]+[A-Za-z0-9+/=]{24}|SQLite format 3\x00|"
    rb"\bBearer[ \t]+[A-Za-z0-9_.~+/=-]{16,}|"
    rb"\b(?:sk-(?:proj-)?|gh[pousr]_)[A-Za-z0-9_-]{20,}|"
    rb"(?:^|\x00|\n)[ \t]*(?:CONFIG_)?[A-Z0-9_]*"
    rb"(?:PASSWORD|PASSPHRASE|API_KEY|ACCESS_TOKEN|BEARER_TOKEN|PAIRING_(?:SECRET|PROOF|CODE))"
    rb"[ \t]*=[ \t]*[\"']?(?!none\b|null\b|false\b|[yn]\b)[^\"'\s\x00#]+", re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def public_ca(path, at):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    pem = path.read_bytes()
    require(len(pem) <= 65536 and re.fullmatch(
        rb"\s*-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----\s*", pem),
        "The public CA must contain exactly one PEM certificate")
    certificate = x509.load_pem_x509_certificate(pem)
    try:
        constraints = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
    except x509.ExtensionNotFound as error:
        raise ValueError('The public PEM has no CA constraints') from error
    require(constraints.ca, "The public PEM contains a leaf certificate")
    try:
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
        require(usage.key_cert_sign, "The public CA cannot sign certificates")
    except x509.ExtensionNotFound:
        pass
    begin = certificate.not_valid_before_utc
    end = certificate.not_valid_after_utc
    require(begin <= at < end, "The public CA was outside its validity period")
    return {"sha256_der": certificate.fingerprint(hashes.SHA256()).hex(),
            "not_before": begin.isoformat(), "not_after": end.isoformat()}


def file_path(root, name):
    path = root / name
    require(path.is_file() and path.resolve() == root / name,
            f"Missing, linked or misplaced artifact: {name}")
    return path


def describe(path, name):
    digest = hashlib.sha256()
    size = 0
    tail = b""
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checked = tail + chunk
            require(not SECRET.search(checked), f"Sensitive content marker in {name}")
            tail = checked[-1024:]
            digest.update(chunk)
            size += len(chunk)
    require(size > 0, f"Empty artifact: {name}")
    return {"size": size, "sha256": digest.hexdigest()}


def partition_layout(table):
    content = table.read_bytes()
    require(0 < len(content) <= TABLE_LIMIT and len(content) % 32 == 0, "Invalid partition table size")
    partitions = {}
    checksum_offset = None
    for start in range(0, len(content), 32):
        raw = content[start:start + 32]
        if raw.startswith(b"\xeb\xeb"):
            require(raw[2:16] == b"\xff" * 14
                    and raw[16:] == hashlib.md5(content[:start], usedforsecurity=False).digest(),
                    "Invalid partition table checksum")
            checksum_offset = start
            break
        magic, kind, subtype, address, size, name, flags = struct.unpack("<HBBII16sI", raw)
        require(magic == 0x50AA and flags == 0 and address >= TABLE_OFFSET + TABLE_LIMIT
                and address % 0x1000 == 0 and size > 0 and address + size <= FLASH_SIZE,
                "Unexpected partition entry")
        label = name.split(b"\x00", 1)[0].decode("ascii")
        require(label not in partitions, "Duplicate partition label")
        partitions[label] = (kind, subtype, address, size)
    require(checksum_offset is not None and content[checksum_offset + 32:] ==
            b"\xff" * (len(content) - checksum_offset - 32), "Invalid partition table terminator")
    spans = sorted((address, address + size) for _, _, address, size in partitions.values())
    require(all(end <= next_start for (_, end), (next_start, _) in zip(spans, spans[1:])),
            "Overlapping partitions")
    require(partitions.get("factory") == (0, 0, 0x10000, 0x400000),
            "Expected the 4 MiB factory partition at 0x10000")
    return partitions


def check_flash(paths, app):
    lines = [line.split() for line in paths["flash_args"].read_text(encoding="ascii").splitlines()
             if line.strip()]
    require(lines and lines[0] == ["--flash_mode", "dio", "--flash_freq", "80m", "--flash_size", "16MB"],
            "Expected the ESP32-S3 N16R8 flash options")
    partitions = partition_layout(paths[TABLE])
    _, _, factory, size = partitions["factory"]
    allowed = {BOOT: (0, TABLE_OFFSET), TABLE: (TABLE_OFFSET, TABLE_LIMIT), app: (factory, size)}
    found = {}
    ranges = []
    for entry in lines[1:]:
        require(len(entry) == 2 and re.fullmatch(r"0x[0-9a-fA-F]+", entry[0]),
                "Invalid flash_args entry")
        offset, name = int(entry[0], 16), entry[1]
        require(name in allowed and name not in found, "Unexpected or duplicate flash file")
        limit = allowed[name][1]
        length = paths[name].stat().st_size
        found[name] = offset
        ranges.append((offset, offset + length))
        require(offset == allowed[name][0] and 0 < length <= limit and offset + length <= FLASH_SIZE,
                f"Flash address or partition boundary violation: {name}")
    require(found.keys() == allowed.keys(), "Missing flash file")
    ranges.sort()
    require(all(end <= next_start for (_, end), (next_start, _) in zip(ranges, ranges[1:])),
            "Overlapping flash images")
    return found


def inspect(root, meta):
    mode = meta.get("mode")
    require(mode in PROJECTS and meta.get("schema") == 1 and meta.get("status") == "PASS"
            and meta.get("idf") == "ESP-IDF v5.5.5"
            and re.fullmatch(r"[a-f0-9]{40}", meta.get("commit", "")), "Invalid successful build receipt")
    at = datetime.fromisoformat(meta["built_at"])
    require(at.tzinfo is not None, "Build timestamp must have a timezone")
    app = PROJECTS[mode]
    names = [f"{app}.{extension}" for extension in ("bin", "elf", "map")]
    names += [BOOT, TABLE, "flash_args", "sdkconfig"]
    lock = meta.get("dependency_lock")
    require(lock == "present" or (mode == "H11_PRE" and lock == "idf-only"),
            "Missing dependency lock for managed components")
    if lock == "present":
        names.append("dependencies.lock")
    if mode in CA_MODES:
        names.append("test-ca.pem")
    paths = {name: file_path(root, name) for name in names}
    flash = check_flash(paths, f"{app}.bin")
    files = {name: describe(path, name) for name, path in paths.items()}
    ca = public_ca(paths["test-ca.pem"], at) if mode in CA_MODES else None
    return {"files": files, "flash_offsets": flash, "public_ca": ca}


def load_metadata(path):
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    require(isinstance(data, dict), "Invalid metadata object")
    return data


def write_metadata(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write("\n")


def record(args):
    root = args.build.resolve(strict=True)
    require(not (root / RECEIPT).exists(), "Build receipt already exists")
    description = load_metadata(root / "project_description.json")
    require(description["project_name"] == PROJECTS[args.mode] and description["target"] == "esp32s3"
            and description["git_revision"] == "v5.5.5", "Build description does not match requested mode or SDK")
    if args.mode in CA_MODES:
        require(args.ca is not None, "Expected the public test CA used in the build")
    elif args.ca:
        raise ValueError("This build mode does not use a test CA")
    lock = "present" if (root / "dependencies.lock").is_file() else "idf-only"
    if lock == "idf-only":
        require(args.mode == "H11_PRE" and all("__" not in name for name in description["build_components"]),
                "Build is missing its managed component lock")
    meta = {"schema": 1, "commit": args.commit, "mode": args.mode, "status": "PASS",
            "idf": args.idf, "built_at": datetime.now(timezone.utc).isoformat(), "dependency_lock": lock}
    inputs = {"sdkconfig": Path(description["config_file"])}
    if args.ca:
        public_ca(args.ca, datetime.fromisoformat(meta["built_at"]))
        inputs["test-ca.pem"] = args.ca
    for name, src in inputs.items():
        describe(src, name)
        with (root / name).open("xb") as target, src.open("rb") as source:
            shutil.copyfileobj(source, target)
    meta.update(inspect(root, meta))
    write_metadata(root / RECEIPT, meta)
    return meta


def verify(root):
    meta = load_metadata(file_path(root, MANIFEST))
    observed = inspect(root, meta)
    require(all(meta.get(name) == value for name, value in observed.items()), "Manifest integrity mismatch")
    expected = set(meta["files"]) | {MANIFEST}
    expected_dirs = {"bootloader", "partition_table"}
    entries = list(root.rglob("*"))
    require({path.relative_to(root).as_posix() for path in entries if path.is_file()} == expected
            and {path.relative_to(root).as_posix() for path in entries if path.is_dir()} == expected_dirs
            and all((path.is_file() or path.is_dir()) and path.resolve() == path for path in entries),
            "Unexpected, missing or linked files in delivery bundle")
    return meta


def create(build, destination):
    meta = load_metadata(file_path(build, RECEIPT))
    observed = inspect(build, meta)
    require(all(meta.get(name) == value for name, value in observed.items()), "Build changed since verification")
    require(not destination.exists(), "Delivery directory already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".zhiya-package-", dir=destination.parent) as scratch:
        staged = Path(scratch).resolve() / "bundle"
        for name in observed["files"]:
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file_path(build, name), target)
        # Only publish recognized provenance fields. Do not copy metadata comments or local paths.
        manifest = {name: meta[name] for name in
                    ("schema", "commit", "mode", "status", "idf", "built_at", "dependency_lock")}
        manifest.update(observed)
        write_metadata(staged / MANIFEST, manifest)
        verify(staged)
        staged.rename(destination)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for action in ("create", "record-build"):
        sub = subs.add_parser(action)
        sub.add_argument("--build", type=Path, required=True)
        if action == "create":
            sub.add_argument("--out", type=Path, required=True)
        else:
            sub.add_argument("--commit", required=True)
            sub.add_argument("--mode", choices=PROJECTS, required=True)
            sub.add_argument("--idf", required=True)
            sub.add_argument("--ca", type=Path)
    subs.add_parser("verify").add_argument("bundle", type=Path)
    subs.add_parser("check-ca").add_argument("certificate", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "check-ca":
            print(json.dumps(public_ca(args.certificate, datetime.now(timezone.utc))))
            return 0
        if args.action == "record-build":
            meta = record(args)
        elif args.action == "create":
            meta = create(args.build.resolve(strict=True), args.out.resolve())
        else:
            meta = verify(args.bundle.resolve(strict=True))
    except (OSError, ValueError, KeyError, TypeError, ImportError, struct.error) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(f"PASS {meta['mode']} {meta['commit']} ({len(meta['files'])} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

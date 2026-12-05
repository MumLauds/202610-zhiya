"""Extract structured, redacted observations from an existing serial capture."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
ESP_LOG = re.compile(r"^[IVDEW] \((\d{1,10})\) [\w.-]+:\s*(.*)")
REQUEST = re.compile(r"^\[(H08|H12 NET)\]\s+(?:req=\d+|version=\d+)")
HEAP = re.compile(r"\b(PSRAM|Internal|DMA) heap bytes:\s*free=(\d+)\s+min=(\d+)\s+largest=(\d+)", re.I)
ERROR_NAMES = {
    "TIMEOUT": "timeout", "DEVICE_TIMEOUT": "timeout",
    "CANCELED": "cancel", "CANCELLED": "cancel", "DEVICE_CANCELED": "cancel",
    "RESOURCE": "resource", "DEVICE_RESOURCE": "resource", "RESOURCE_BUSY": "resource",
}
H12_CODES = {"2": "resource", "10": "timeout", "11": "cancel"}
H12_MEDIA_ERRORS = {"2": "resource", "3": "timeout", "4": "cancel"}
RUNTIME_FAULTS = (
    ("guru_meditation", r"\bGuru Meditation Error\b"),
    ("watchdog", r"\b(?:task watchdog got triggered|interrupt wdt timeout|watchdog(?: timer)? (?:timeout|reset))\b"),
    ("brownout", r"\bBrownout detector was triggered\b"),
    ("panic", r"\b(?:panic(?:'ed)?|abort\(\) was called|stack overflow)\b"),
)
EVIDENCE = ("boot", "reset", "elf_sha", "idf", "wifi", "sntp", "heap", "stack", "jpeg",
            "request", "timeout", "cancel", "resource", "watchdog", "guru_meditation", "panic", "brownout")


def field(message, key, pattern=r"\d{1,10}"):
    match = re.search(rf"(?<!\S){key}=({pattern})(?=\s|$)", message)
    return match[1] if match else None


def inspect_line(raw):
    line = ANSI.sub("", raw).strip()
    prefixed = ESP_LOG.fullmatch(line)
    message = prefixed[2] if prefixed else line
    events = []
    if re.match(r"^ESP-ROM:esp32s3[-\w]*\b", line, re.I):
        events.append(("boot", {"source": "ESP32-S3 ROM"}))
    reset = re.match(r"^rst:0x([0-9a-f]{1,4})\s*\(([A-Z0-9_]{1,40})\)", line, re.I)
    if reset:
        events.append(("reset", {"code": int(reset[1], 16)}))
        cause = reset[2].upper()
        if "WDT" in cause:
            events.append(("watchdog", {"source": "ROM reset reason"}))
        if "BROWN" in cause:
            events.append(("brownout", {"source": "ROM reset reason"}))
    elif message == "Rebooting...":
        events.append(("reset", {"source": "reboot notice"}))
    elf = re.fullmatch(r"ELF file SHA256:\s*([0-9a-f]{7,64})\.{0,3}", message, re.I)
    if elf:
        events.append(("elf_sha", {"prefix": elf[1].lower()}))
    idf = re.fullmatch(r"ESP-IDF:\s*(v\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)(?:[-+][\w.-]+)?", message)
    if idf is None:
        idf = re.match(r"^ESP-IDF (v\d{1,2}\.\d{1,2}(?:\.\d{1,2})?) 2nd stage bootloader\b", message)
    if idf:
        events.append(("idf", {"version": idf[1]}))

    if line.startswith(("[H08]", "[H11]")) or prefixed:
        wifi = field(message, "wifi", "IP|STOPPED|CONNECTING|DHCP|BACKOFF|ONLINE|OFFLINE|IDLE|UNCONFIGURED|DISCONNECTED|DRAINING|ERROR")
        if wifi:
            events.append(("wifi", {"state": wifi}))
        elif re.match(r"^got ip:", message):
            events.append(("wifi", {"state": "IP"}))
        clock = field(message, "clock", "SYNCED|UNSYNCED|SYNCING|WAITING")
        if clock:
            events.append(("sntp", {"state": clock}))

    heap = HEAP.fullmatch(message)
    if heap:
        events.append(("heap", {"region": heap[1].upper(), "free_bytes": int(heap[2]),
                                "minimum_free_bytes": int(heap[3]), "largest_free_bytes": int(heap[4])}))
    if prefixed or line.startswith(("[H08]", "[H11]", "[DEMO audio]")):
        for key, task in (("sys_evt_stack_low_water", "sys_evt"), ("owner_stack_free", "audio"),
                          ("stack_free", "jpeg" if message.startswith("JPEG worker") else
                           "audio" if message.startswith("Audio worker") else
                           "network" if line.startswith("[H08]") else
                           "media" if message.startswith("owner step_ms=") else "worker")):
            match = field(message, key)
            if match:
                events.append(("stack", {"task": task, "free_bytes": int(match)}))
        h11_stack = re.fullmatch(r"(?:\[H11\] )?(?:coordinator stack low water|stack_low_water)=(\d{1,10})(?: B)?", message)
        if h11_stack:
            events.append(("stack", {"task": "h11", "free_bytes": int(h11_stack[1])}))

    jpeg = re.fullmatch(r"JPEG (\d{1,5})x(\d{1,5}) \d+ B decoded in (\d{1,12}) us", message)
    rgb = re.fullmatch(r"page=\d+ RGB565=(\d{1,5})x(\d{1,5}) checksum=[0-9a-f]{8}", message)
    if jpeg or rgb:
        event = {"result": "decoded", "width": int((jpeg or rgb)[1]), "height": int((jpeg or rgb)[2])}
        if jpeg:
            event["elapsed_us"] = int(jpeg[3])
        events.append(("jpeg", event))
    elif message.startswith(("JPEG decode rejected ", "JPEG header rejected ", "JPEG decoder work buffer unavailable")):
        events.append(("jpeg", {"result": "rejected"}))

    request = REQUEST.match(message)
    if request:
        info = {"source": request[1], "transport": "HTTPS" if request[1] == "H12 NET" else "unspecified"}
        for key in ("http", "elapsed_ms", "budget_ms", "attempts", "bytes", "received", "declared"):
            value = field(message, key)
            if value is not None:
                info[key] = int(value)
        fields = {key: field(message, key, "[A-Z0-9_]{1,35}") for key in ("status", "cause")}
        classified = {}
        if request[1] == "H12 NET":
            media = field(message, "media_error")
            info.update({key: int(value) for key, value in fields.items() if value and value.isascii() and value.isdigit()})
            if media is not None:
                info["media_error"] = int(media)
            # A media deadline can cancel the transport. Report the media outcome
            # and retain both transport fields on the underlying request row.
            if media in H12_MEDIA_ERRORS:
                classified[H12_MEDIA_ERRORS[media]] = "media_error"
            else:
                classified.update({H12_CODES[value]: key for key, value in fields.items() if value in H12_CODES})
        else:
            classified.update({ERROR_NAMES[value]: key for key, value in fields.items() if value in ERROR_NAMES})
        if "http" in info or "elapsed_ms" in info:
            events.append(("request", info))
        events.extend((kind, {"source": request[1], "field": key}) for kind, key in classified.items())

    for kind, pattern in RUNTIME_FAULTS:
        # Never copy panic text, task names, register values, or backtraces from the input.
        if re.match(pattern, message, re.I) or (
                prefixed and re.search(pattern, message, re.I)
                and re.search(r"\) (?:task_wdt|esp_system|panic|brownout):", line)):
            events.append((kind, {}))
    return events, int(prefixed[1]) if prefixed else None


def analyze(lines):
    result = []
    boot = 0
    last_line = 0
    for last_line, raw in enumerate(lines, 1):
        events, tick = inspect_line(raw)
        for event, fields in events:
            if event == "boot":
                boot += 1
            result.append(dict(event=event, line=last_line, boot=boot or None,
                               uptime_ms=tick, **fields))
    counts = Counter(row["event"] for row in result)
    return {
        "schema": 1, "status": "OBSERVED" if result else "NOT_RUN",
        "business_acceptance": "NOT_RUN", "physical_screen": "NOT_RUN", "long_term_leak_test": "NOT_RUN",
        "lines_read": last_line,
        "observations": {name: {"status": "OBSERVED" if counts[name] else "NOT_RUN",
                                "count": counts[name]} for name in EVIDENCE},
        "events": result,
    }


def report(out, result):
    out.mkdir(parents=True, exist_ok=False)
    (out / "serial-report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    lines = ["# Serial evidence", "", f"Log evidence **{result['status']}**. Lines read {result['lines_read']}.",
             "", "Business acceptance, physical screen behavior and long-term leak testing are NOT_RUN.",
             "HTTP 0 indicates that the record has no HTTP response code. Boot and reset counts reflect log markers.",
             "", "| Evidence | State | Count |", "| --- | --- | ---: |"]
    lines.extend(f"| {name} | {value['status']} | {value['count']} |"
                 for name, value in result["observations"].items())
    lines.extend(("", "| Line | Boot | Evidence | Fields |", "| ---: | ---: | --- | --- |"))
    for row in result["events"]:
        fields = ", ".join(f"{key}={value}" for key, value in row.items()
                           if key not in {"line", "boot", "event"} and value is not None)
        lines.append(f"| {row['line']} | {row['boot'] or '—'} | {row['event']} | {fields} |")
    (out / "serial-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial_log", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New report directory")
    args = parser.parse_args()
    try:
        with args.serial_log.open(encoding="utf-8-sig", errors="replace") as source:
            result = analyze(source)
        report(args.out, result)
    except OSError as error:
        print(f"Cannot read input or write reports (OS error {error.errno}).", file=sys.stderr)
        return 1
    print(result["status"])
    return 0 if result["events"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Private USB serial bridge. Never write raw logs or pairing material to disk."""
import re
import threading
import time
from collections import deque

STATUS = re.compile(r"\[H08\] wifi=(\w+) ip=[\d.]+ RSSI=(-?\d+) retries=(\d+) reason=(\d+) error=(ESP_\w+) clock=(\w+)")
MEDIA = re.compile(r"\[H11 media\] state=(\d+) error=(\d+) net_stack_free=(\d+) B")
ATTACH = re.compile(r"H11 image attached width=(\d+) height=(\d+)")
TIMING = re.compile(r"\[H11\] assignment_started_ms=(\d+) visible_until_ms=(\d+) lvgl_detached_ms=(\d+) now_ms=(\d+) assignment_ticket=(\d+)")
BACK = re.compile(r"H14 back media_state=(\d+) release_to_render_ms=(\d+)")
ATTACH_ERROR = re.compile(r"H11 image attach unavailable state=(\d+) error=(\d+)")

class SerialLab:
    def __init__(self, port, transport=None):
        if transport is None:
            import serial
            transport = serial.Serial(port=None, baudrate=115200, timeout=0.2,
                                      write_timeout=2, rtscts=False, dsrdtr=False)
            transport.dtr = False
            transport.rts = False
            transport.port = port
            transport.open()
        self.io = transport
        self.cv = threading.Condition()
        self.stop = threading.Event()
        self.reply = {}
        self.samples = deque(maxlen=100)
        self.failure = False
        self.thread = threading.Thread(target=self._read, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(2)
        self.io.close()

    def _line(self, line):
        with self.cv:
            if line.startswith("[H11] public_pair="):
                self.reply["pair"] = line.removeprefix("[H11] public_pair=")
            elif line == "[H11] pair unavailable":
                self.reply["pair"] = ""
            elif line in ("[H11] claim queued", "[H11] claim unavailable"):
                self.reply["claim"] = line.endswith("queued")
            elif line.startswith("[H08] join="):
                self.reply["join"] = line.removeprefix("[H08] join=")
            elif line.startswith("[H08] leave="):
                self.reply["leave"] = line.removeprefix("[H08] leave=")
            for key, pattern in (("wifi", STATUS), ("media", MEDIA), ("attach", ATTACH), ("attach_error", ATTACH_ERROR), ("timing", TIMING), ("back", BACK)):
                match = pattern.search(line)
                if match:
                    values = list(match.groups())
                    self.samples.append({"kind": key, "values": values})
                    if key == "wifi":
                        self.reply["status"] = values
                    elif key == "timing":
                        self.reply["timing"] = values
            self.cv.notify_all()

    def _read(self):
        buf = bytearray()
        try:
            while not self.stop.is_set():
                chunk = self.io.read(256)
                for byte in chunk:
                    if byte in (10, 13):
                        if buf:
                            self._line(buf.decode("utf-8", errors="replace"))
                            buf.clear()
                    elif len(buf) < 2048:
                        buf.append(byte)
                    else:
                        buf.clear()
        except Exception:
            with self.cv:
                self.failure = True
                self.cv.notify_all()

    def send(self, command):
        data = (command + "\n").encode("utf-8")
        if self.io.write(data) != len(data):
            raise RuntimeError("Incomplete serial write")

    def query(self, command, key, timeout=3):
        with self.cv:
            self.reply.pop(key, None)
            self.send(command)
            if not self.cv.wait_for(lambda: key in self.reply or self.failure, timeout):
                raise TimeoutError("No serial response for " + key)
            if self.failure:
                raise RuntimeError("Serial connection failed")
            return self.reply.pop(key)

    def timing(self):
        return tuple(map(int, self.query("h11stack", "timing")))

    def status(self):
        return self.query("status", "status")

    def wait_wifi(self, seconds=30):
        deadline = time.monotonic() + seconds
        while True:
            status = self.status()
            if status[0] == "IP" and status[-1] == "SYNCED":
                return status
            if time.monotonic() >= deadline or status[0] in ("DISCONNECTED", "STOPPED"):
                return status
            time.sleep(1)

    def join(self, ssid, password, current):
        # UART command input is hidden by firmware. Never echo or persist credentials.
        for value, low, high in ((ssid, 1, 32), (password, 0, 63)):
            if not low <= len(value.encode("utf-8")) <= high or any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ValueError("Invalid Wi-Fi input")
        if password and len(password.encode("utf-8")) < 8:
            raise ValueError("Wi-Fi password must be blank or 8-63 bytes")
        # An unconfigured device has not initialized the Wi-Fi owner yet;
        # its leave command returns ESP_ERR_INVALID_STATE. Join initializes it.
        if current[0] not in ("UNCONFIGURED", "STOPPED"):
            if self.query("leave", "leave") != "ESP_OK":
                raise RuntimeError("Wi-Fi leave failed")
            deadline = time.monotonic() + 5
            while self.status()[0] != "STOPPED":
                if time.monotonic() >= deadline:
                    raise TimeoutError("Wi-Fi did not stop")
                time.sleep(0.2)
        # The three lines follow the firmware's join/read_line protocol.
        result = self.query("join\n" + ssid + "\n" + password, "join", timeout=15)
        if result != "ESP_OK":
            raise RuntimeError("Wi-Fi join failed")
        return self.wait_wifi(60)

    def public_pair(self, seconds=60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = self.query("pair", "pair")
            if value:
                return value
            time.sleep(0.5)
        raise TimeoutError("Open online reading / retry binding on the board")

    def claim(self, code):
        if not re.fullmatch(r"[0-9]{8}", code):
            raise ValueError("Invalid claim format")
        if not self.query("claim " + code, "claim"):
            raise RuntimeError("Board refused claim; no automatic retry")

    def evidence(self):
        with self.cv:
            return list(self.samples)

"""P-Light (Pinying "PYLamp-4C") BLE protocol.

Reverse-engineered from the "P-light controller" Android app
(com.aquapinyin.control 1.1.2, AquaPinyin.dll). Pure Python, no BLE
dependency, so it can be reused by the Home Assistant integration.

Keep this module standard-library only: the standalone tester (tester/) loads it
by file path in an environment without Home Assistant or bleak.

Transport: GATT service 0xFFE0, characteristic 0xFFE1 (write + notify).
All frames are fixed length and end with an 8-bit additive checksum.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"

# Advertised name prefixes the app accepts.
NAME_PREFIXES = ("PY4C", "PYLamp-4C")
DEFAULT_PIN = "12345678"

SET = 0xAD  # write/command frames
GET = 0xBD  # query frames and all device replies

# Command codes (byte 2 of a SET frame)
CMD_POWER = 0x01
CMD_BRIGHTNESS = 0x02
CMD_SPEED = 0x03
CMD_PWM = 0x04  # single channel: value, channel (3 = white)
CMD_COLOR = 0x05  # R, G, B in percent
CMD_TIME = 0x06
CMD_SCENE = 0x07
CMD_PROGRAM = 0x08  # select timer program (preset or DIY)
CMD_DIY_HEADER = 0x09
CMD_DIY_POINT = 0x0A
CMD_DEMO = 0x0B
CMD_DIY_PREVIEW = 0x0C
CMD_CHANGE_PIN = 0x20
CMD_RENAME = 0x21

# Query codes (byte 2 of a GET frame) and replies (code | 0x80)
Q_STATUS = 0x01
Q_DIY = 0x02
Q_AUTH = 0x0A
R_STATUS = 0x81
R_DIY_HEADER = 0x82
R_DIY_POINT = 0x83
R_AUTH = 0x8A

WHITE_CHANNEL = 3

WORK_MODES = {0: "manual", 1: "scene", 2: "program"}

# Scene ids 0..7 and the colour/white the app shows for each.
SCENES = {
    0: "scene_1",  # RGB 30% / W 30%
    1: "scene_2",  # all off (RGB 0 / W 0)
    2: "scene_3",  # RGB 100% / W 100%
    3: "scene_4",  # blue-ish (R0 G10 B100) / W 0
    4: "scene_5",  # red + white
    5: "scene_6",  # blue + white
    6: "scene_7",  # white only
    7: "scene_8",  # RGB 100% / W 0
}

# Timer programs: 0-2 factory presets, 3-5 user DIY programs.
PROGRAMS = {
    0: "Japanese style",
    1: "Dutch style",
    2: "Jungle style",
    3: "DIY 1",
    4: "DIY 2",
    5: "DIY 3",
}


def checksum(data: bytes | bytearray | list[int]) -> int:
    return sum(data) & 0xFF


def _frame(head: int, code: int, *params: int) -> bytes:
    """9-byte frame: head 06 code p1..p5 (FF-padded) checksum."""
    body = [head, 0x06, code, *params]
    if len(body) > 8:
        raise ValueError("too many params")
    body += [0xFF] * (8 - len(body))
    return bytes(body + [checksum(body)])


def _pct(v: int) -> int:
    v = int(v)
    if not 0 <= v <= 100:
        raise ValueError(f"percent out of range: {v}")
    return v


def _program_byte(pid: int) -> int:
    # app: id > 2 ? id + 125 : id   (DIY 1..3 -> 0x80..0x82)
    if not 0 <= pid <= 5:
        raise ValueError("program id must be 0..5")
    return pid + 125 if pid > 2 else pid


# ---- frame builders -------------------------------------------------------


def auth(pin: str = DEFAULT_PIN) -> bytes:
    return _pin_frame(GET, Q_AUTH, pin)


def change_pin(new_pin: str) -> bytes:
    return _pin_frame(SET, CMD_CHANGE_PIN, new_pin)


def _pin_frame(head: int, code: int, pin: str) -> bytes:
    if not (pin.isascii() and pin.isdigit()) or len(pin) > 8:
        raise ValueError("PIN must be up to 8 digits")
    k = pin.ljust(8, "0")
    # "{6}{7} {4}{5} {2}{3} {0}{1}" then each pair parsed as hex
    key = [int(k[i : i + 2], 16) for i in (6, 4, 2, 0)]
    body = [head, 0x06, code, *key, 0xFF]
    return bytes(body + [checksum(body)])


def query_status() -> bytes:
    return _frame(GET, Q_STATUS)


def query_program(pid: int) -> bytes:
    return _frame(GET, Q_DIY, _program_byte(pid))


def power(on: bool) -> bytes:
    return _frame(SET, CMD_POWER, 1 if on else 0)


def brightness(pct: int) -> bytes:
    return _frame(SET, CMD_BRIGHTNESS, _pct(pct))


def speed(value: int) -> bytes:
    return _frame(SET, CMD_SPEED, int(value) & 0xFF)


def color(r: int, g: int, b: int) -> bytes:
    return _frame(SET, CMD_COLOR, _pct(r), _pct(g), _pct(b))


def white(pct: int) -> bytes:
    return _frame(SET, CMD_PWM, _pct(pct), WHITE_CHANNEL)


def scene(sid: int) -> bytes:
    if not 0 <= sid <= 7:
        raise ValueError("scene id must be 0..7")
    return _frame(SET, CMD_SCENE, sid)


def program(pid: int) -> bytes:
    return _frame(SET, CMD_PROGRAM, _program_byte(pid))


def demo() -> bytes:
    return _frame(SET, CMD_DEMO)


def sync_time(now: datetime | None = None) -> bytes:
    now = now or datetime.now()
    dow = now.isoweekday()  # Mon=1 .. Sun=7 (app maps Sunday 0 -> 7)
    return _frame(SET, CMD_TIME, now.hour, now.minute, now.second, dow)


def rename(name: str) -> bytes:
    raw = name.encode()[:16]
    body = [SET, len(raw) + 1, CMD_RENAME, *raw]
    return bytes(body + [checksum(body)])


# ---- reply parsing --------------------------------------------------------


@dataclass
class Status:
    power: bool
    brightness: int
    speed: int
    work_mode: int
    scene: int | None
    program: int | None
    red: int
    green: int
    blue: int
    white: int
    # The reply bytes, for diagnostics; not part of the state (equal states compare equal).
    raw: bytes = field(default=b"", compare=False, repr=False)

    @property
    def mode_name(self) -> str:
        return WORK_MODES.get(self.work_mode, f"unknown({self.work_mode})")


def checksum_ok(data: bytes) -> bool:
    """Check the trailing additive checksum of a reply.

    Replies use the same layout as commands, ``head len code ... checksum`` with
    ``len + 3`` bytes in total (confirmed on a PY4C lamp):
      auth   bd 06 8a 01 ff ff ff ff 4a
      status bd 0a 81 00 28 00 00 01 00 00 64 05 da
    """
    try:
        d = data[data.index(GET) :]
    except ValueError:
        return False
    if len(d) < 4:
        return False
    end = d[1] + 3
    return end <= len(d) and checksum(d[: end - 1]) == d[end - 1]


def parse(data: bytes, verify_checksum: bool = True) -> Status | dict | None:
    """Parse a notification. Returns Status, a dict for other replies, or None.

    Corrupted frames come back as ``{"type": "bad_checksum"}`` or
    ``{"type": "invalid_status"}`` (values out of range), so the caller can log
    them; they must not be treated as lamp state.
    """
    try:
        i = data.index(GET)
    except ValueError:
        return None
    d = data[i:]
    if len(d) < 4:
        return None
    if verify_checksum and not checksum_ok(d):
        return {"type": "bad_checksum", "raw": data.hex(" ")}
    code = d[2]
    if code == R_STATUS and len(d) >= 12 and (d[4] > 100 or max(d[8:12]) > 100):
        # Brightness and channels are percentages; anything else is a garbled frame.
        return {"type": "invalid_status", "raw": data.hex(" ")}
    if code == R_AUTH and d[1] == 0x06:
        return {"type": "auth", "ok": d[3] == 1}
    if code == R_STATUS and len(d) >= 12:
        mode = d[6]
        p = d[7]
        return Status(
            power=d[3] > 0,
            brightness=d[4],
            speed=d[5],
            work_mode=mode,
            scene=p if mode == 1 else None,
            program=(p if p < 128 else p - 125) if mode == 2 else None,
            red=d[8],
            green=d[9],
            blue=d[10],
            white=d[11],
            raw=bytes(data),
        )
    if code == R_DIY_HEADER and len(d) >= 5:
        return {"type": "program_header", "id": d[3], "count": d[4]}
    if code == R_DIY_POINT and len(d) >= 10:
        return {
            "type": "program_point",
            "time": f"{d[4]:02d}:{d[5]:02d}",
            "rgb": (d[6], d[7], d[8]),
            "white": d[9],
        }
    return {"type": "unknown", "raw": data.hex(" ")}

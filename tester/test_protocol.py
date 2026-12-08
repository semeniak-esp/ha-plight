"""Offline checks that frames match what the Android app builds."""

from datetime import datetime

import plight_protocol as p


def h(b: bytes) -> str:
    return b.hex(" ")


def test_auth_default_pin():
    # "12345678" -> "78 56 34 12", BD 06 0A key FF cs
    assert h(p.auth("12345678")) == "bd 06 0a 78 56 34 12 ff " + f"{(0xBD+6+0x0A+0x78+0x56+0x34+0x12+0xFF)&0xFF:02x}"


def test_short_pin_padded_with_zeros():
    assert p.auth("1234")[3:7] == bytes([0x00, 0x00, 0x34, 0x12])


def test_simple_frames():
    assert h(p.power(True)) == "ad 06 01 01 ff ff ff ff b1"
    assert h(p.power(False)) == "ad 06 01 00 ff ff ff ff b0"
    assert h(p.brightness(50)) == "ad 06 02 32 ff ff ff ff e3"
    assert h(p.white(100)) == "ad 06 04 64 03 ff ff ff 1b"
    assert h(p.color(10, 20, 30)) == "ad 06 05 0a 14 1e ff ff f2"
    assert h(p.query_status()) == "bd 06 01 ff ff ff ff ff bf"


def test_program_ids():
    assert p.program(2)[3] == 2
    assert p.program(3)[3] == 0x80
    assert p.program(5)[3] == 0x82


def test_time():
    f = p.sync_time(datetime(2026, 12, 6, 14, 5, 9))  # Sunday
    assert list(f[2:8]) == [0x06, 14, 5, 9, 7, 0xFF]


def _reply(*body: int) -> bytes:
    """Reply in the lamp's real layout: head len code ... checksum."""
    return bytes([*body, p.checksum(body)])


def test_parse_status():
    raw = _reply(0xBD, 0x0A, 0x81, 1, 80, 0, 2, 0x80, 10, 20, 30, 40)
    s = p.parse(raw)
    assert s.power and s.brightness == 80 and s.work_mode == 2
    assert s.program == 3 and s.scene is None
    assert (s.red, s.green, s.blue, s.white) == (10, 20, 30, 40)


def test_parse_real_status_capture():
    s = p.parse(bytes.fromhex("bd 0a 81 00 28 00 00 01 00 00 64 05 da"))
    assert not s.power and s.brightness == 40 and s.mode_name == "manual"
    assert (s.red, s.green, s.blue, s.white) == (0, 0, 100, 5)


def test_parse_auth():
    assert p.parse(bytes.fromhex("bd 06 8a 01 ff ff ff ff 4a")) == {"type": "auth", "ok": True}
    assert p.parse(_reply(0xBD, 6, 0x8A, 0, 0xFF, 0xFF, 0xFF, 0xFF)) == {"type": "auth", "ok": False}
    assert p.parse(bytes.fromhex("bd 06 8a 01 ff ff ff ff 4b"))["type"] == "bad_checksum"


def test_checksums_are_last_byte():
    for f in (p.power(True), p.scene(4), p.program(4), p.demo(), p.auth()):
        assert f[-1] == sum(f[:-1]) & 0xFF and len(f) == 9

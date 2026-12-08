"""Reply validation in the integration's protocol module."""

from __future__ import annotations

from custom_components.plight import protocol as p


def _status_frame(bright: int = 100, rgbw=(10, 20, 30, 40)) -> bytes:
    """Status reply in the outgoing-frame layout: head len code ... checksum."""
    body = [p.GET, 10, p.R_STATUS, 1, bright, 0, 0, 0, *rgbw]
    return bytes(body + [p.checksum(body)])


def test_checksum_ok_for_length_byte_layout() -> None:
    assert p.checksum_ok(_status_frame())
    assert p.checksum_ok(p.query_status())  # any 9-byte frame from the builders


# Replies captured from a real PY4C lamp.
REAL_AUTH_OK = bytes.fromhex("bd 06 8a 01 ff ff ff ff 4a")
REAL_STATUS = bytes.fromhex("bd 0a 81 00 28 00 00 01 00 00 64 05 da")


def test_real_lamp_replies_pass_checksum_and_parse() -> None:
    assert p.checksum_ok(REAL_AUTH_OK)
    assert p.checksum_ok(REAL_STATUS)
    assert p.parse(REAL_AUTH_OK) == {"type": "auth", "ok": True}
    status = p.parse(REAL_STATUS)
    assert isinstance(status, p.Status)
    assert (status.power, status.brightness, status.work_mode) == (False, 40, 0)
    assert (status.red, status.green, status.blue, status.white) == (0, 0, 100, 5)


def test_truncated_reply_fails_checksum() -> None:
    assert not p.checksum_ok(REAL_STATUS[:-1])
    assert not p.checksum_ok(bytes.fromhex("bd 06 8a 01"))


def test_checksum_mismatch_detected() -> None:
    frame = bytearray(_status_frame())
    frame[8] ^= 0x01
    assert not p.checksum_ok(bytes(frame))


def test_parse_rejects_bad_checksum() -> None:
    frame = bytearray(_status_frame())
    frame[-1] ^= 0xFF
    assert p.parse(bytes(frame))["type"] == "bad_checksum"
    assert isinstance(p.parse(bytes(frame), verify_checksum=False), p.Status)
    assert isinstance(p.parse(_status_frame()), p.Status)


def test_parse_rejects_out_of_range_status() -> None:
    assert p.parse(_status_frame(bright=150))["type"] == "invalid_status"
    assert p.parse(_status_frame(rgbw=(0, 0, 101, 0)))["type"] == "invalid_status"
    status = p.parse(_status_frame())
    assert (status.brightness, status.red, status.white) == (100, 10, 40)


def test_builders_reject_out_of_range_values() -> None:
    import pytest

    for bad in (
        lambda: p.brightness(101),
        lambda: p.color(0, -1, 0),
        lambda: p.white(150),
        lambda: p.scene(8),
        lambda: p.program(6),
        lambda: p.auth("12ab"),
        lambda: p.auth("123456789"),
    ):
        with pytest.raises(ValueError):
            bad()


def test_parse_ignores_frames_without_reply_head() -> None:
    assert p.parse(bytes.fromhex("ad 06 01 01 ff ff ff ff b5")) is None
    assert p.parse(bytes.fromhex("bd 06")) is None
    assert not p.checksum_ok(bytes.fromhex("ad 06 01"))


def test_protocol_imports_only_the_standard_library() -> None:
    """The standalone tester loads protocol.py without Home Assistant or bleak."""
    import ast
    from pathlib import Path
    import sys

    tree = ast.parse(Path(p.__file__).read_text())
    modules = {
        alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0] for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0
    }
    assert modules <= sys.stdlib_module_names | {"__future__"}, modules


def test_status_equality_ignores_raw_bytes() -> None:
    a = p.parse(bytes.fromhex("bd 0a 81 00 28 00 00 01 00 00 64 05 da"))
    b = p.Status(**{**a.__dict__, "raw": b"\x00"})
    assert a == b

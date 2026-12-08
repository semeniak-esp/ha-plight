#!/usr/bin/env python3
"""Small interactive tester for P-Light BLE aquarium lamps.

Usage:
    python plight_test.py scan
    python plight_test.py connect <MAC> [--pin 12345678]

Every frame sent and received is printed in hex, so results can be
compared with what the lamp actually does.
"""

from __future__ import annotations

import argparse
import asyncio
import shlex
import sys

from bleak import BleakClient, BleakScanner

import plight_protocol as p

HELP = """commands:
  status                 query current state
  on | off               power
  bright <0-100>         master brightness
  color <r> <g> <b>      RGB channels, percent 0-100 each
  white <0-100>          white channel
  scene <0-7>            built-in scene
  program <0-5>          timer program (0 Japanese, 1 Dutch, 2 Jungle, 3-5 DIY 1-3)
  showprog <0-5>         read the points of a timer program
  speed <n>              effect speed
  time                   sync the lamp clock to this computer
  demo                   run the demo
  raw <hex bytes>        send raw bytes, checksum appended if --cs given last
  help | quit"""


def _adapter_kw(adapter: str | None) -> dict:
    return {"bluez": {"adapter": adapter}} if adapter else {}


async def scan(timeout: float, adapter: str | None) -> None:
    print(f"Scanning {timeout:.0f}s on {adapter or 'default adapter'} ...")
    found = await BleakScanner.discover(timeout=timeout, return_adv=True, **_adapter_kw(adapter))
    hits = 0
    for addr, (dev, adv) in sorted(found.items(), key=lambda x: -x[1][1].rssi):
        name = adv.local_name or dev.name or ""
        mark = "  <-- P-Light" if name.startswith(p.NAME_PREFIXES) else ""
        hits += bool(mark)
        print(f"{addr}  rssi={adv.rssi:4d}  {name!r}{mark}")
    print(f"{len(found)} devices, {hits} P-Light lamp(s)")


class Lamp:
    def __init__(self, client: BleakClient):
        self.client = client
        self.auth_event = asyncio.Event()
        self.auth_ok = False

    def on_notify(self, _char, data: bytearray) -> None:
        ok = "ok" if p.checksum_ok(bytes(data)) else "MISMATCH"
        print(f"  << {bytes(data).hex(' ')}   (checksum {ok})")
        msg = p.parse(bytes(data))
        if isinstance(msg, p.Status):
            print(
                f"     power={'on' if msg.power else 'off'} bright={msg.brightness} "
                f"mode={msg.mode_name} scene={msg.scene} program={msg.program} "
                f"R={msg.red} G={msg.green} B={msg.blue} W={msg.white} speed={msg.speed}"
            )
        elif isinstance(msg, dict):
            print(f"     {msg}")
            if msg.get("type") == "auth":
                self.auth_ok = msg["ok"]
                self.auth_event.set()

    async def send(self, frame: bytes) -> None:
        print(f"  >> {frame.hex(' ')}")
        await self.client.write_gatt_char(p.CHAR_UUID, frame, response=False)
        await asyncio.sleep(0.15)


async def connect(address: str, pin: str, adapter: str | None) -> None:
    print(f"Connecting to {address} via {adapter or 'default adapter'} ...")
    async with BleakClient(address, timeout=20, **_adapter_kw(adapter)) as client:
        print("Connected. Services:")
        for s in client.services:
            print(f"  {s.uuid}")
            for c in s.characteristics:
                print(f"    {c.uuid} {','.join(c.properties)}")

        lamp = Lamp(client)
        await client.start_notify(p.CHAR_UUID, lamp.on_notify)

        print(f"Authenticating with PIN {pin} ...")
        await lamp.send(p.auth(pin))
        try:
            await asyncio.wait_for(lamp.auth_event.wait(), 5)
            print("PIN accepted." if lamp.auth_ok else "PIN REJECTED.")
        except asyncio.TimeoutError:
            print("No auth reply (continuing anyway).")

        await lamp.send(p.query_status())
        await lamp.send(p.sync_time())
        print(HELP)
        await repl(lamp)


async def repl(lamp: Lamp) -> None:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, lambda: input("plight> "))
        args = shlex.split(line)
        if not args:
            continue
        cmd, *a = args
        n = [int(x) for x in a if x.lstrip("-").isdigit()]
        try:
            match cmd:
                case "quit" | "exit" | "q":
                    return
                case "help" | "?":
                    print(HELP)
                case "status":
                    await lamp.send(p.query_status())
                case "on":
                    await lamp.send(p.power(True))
                case "off":
                    await lamp.send(p.power(False))
                case "bright":
                    await lamp.send(p.brightness(n[0]))
                case "color":
                    await lamp.send(p.color(n[0], n[1], n[2]))
                case "white":
                    await lamp.send(p.white(n[0]))
                case "scene":
                    await lamp.send(p.scene(n[0]))
                case "program":
                    await lamp.send(p.program(n[0]))
                case "showprog":
                    await lamp.send(p.query_program(n[0]))
                case "speed":
                    await lamp.send(p.speed(n[0]))
                case "time":
                    await lamp.send(p.sync_time())
                case "demo":
                    await lamp.send(p.demo())
                case "raw":
                    hexes = [x for x in a if x != "--cs"]
                    data = bytes(int(x, 16) for x in hexes)
                    if "--cs" in a:
                        data += bytes([p.checksum(data)])
                    await lamp.send(data)
                case _:
                    print("unknown command, type help")
                    continue
            await asyncio.sleep(0.3)
            if cmd not in ("status", "showprog", "raw", "help", "?"):
                await lamp.send(p.query_status())
        except (IndexError, ValueError) as e:
            print(f"bad arguments: {e}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--adapter", help="Bluetooth adapter to use, e.g. hci1 (see: bluetoothctl list)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--timeout", type=float, default=15)
    c = sub.add_parser("connect")
    c.add_argument("address")
    c.add_argument("--pin", default=p.DEFAULT_PIN)
    args = ap.parse_args()
    try:
        if args.cmd == "scan":
            asyncio.run(scan(args.timeout, args.adapter))
        else:
            asyncio.run(connect(args.address, args.pin, args.adapter))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()

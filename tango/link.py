"""Messages to ROAREE: one JSON object per UDP datagram (default port 47013).

  {"v":1,"type":"control","src":"tango","t":..,"name":"mute_radar","value":true}  on every change
  {"v":1,"type":"controls","src":"tango","t":..,"connected":true,"state":{..}}  once a second

`connected` is false when the controller is unplugged. ROAREE shows the controller
as lost on connected=false or a missing heartbeat, and applies the switch positions in
`state` so it matches the physical switches.
"""
from __future__ import annotations

import json
import socket
import time

SCHEMA_VERSION = 1


def control_msg(name: str, value, t: float | None = None, src: str = "tango") -> bytes:
    return json.dumps({"v": SCHEMA_VERSION, "type": "control", "src": src, "t": time.time() if t is None else t,
                       "name": name, "value": value}, separators=(",", ":")).encode()


def state_msg(state: dict, connected: bool, t: float | None = None, src: str = "tango") -> bytes:
    return json.dumps({"v": SCHEMA_VERSION, "type": "controls", "src": src, "t": time.time() if t is None else t,
                       "connected": connected, "state": state}, separators=(",", ":")).encode()


class Link:
    def __init__(self, addr: tuple[str, int]):
        self.addr = addr
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, data: bytes) -> None:
        try:
            self.sock.sendto(data, self.addr)
        except OSError:
            pass  # C2 not up yet; the next heartbeat retries

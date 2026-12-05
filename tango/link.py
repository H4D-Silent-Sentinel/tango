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


def sticks_msg(cmd, t: float | None = None, src: str = "tango") -> bytes:
    """Flight sticks for the pursuer. One datagram, default UDP port 47014.

    Sent by `tango fly`. ROAREE does not listen on this port. `seq` counts up by one per
    message so the pursuer can drop late or duplicate datagrams.
    """
    msg = {
        "v": SCHEMA_VERSION,
        "type": "sticks",
        "src": src,
        "t": time.time() if t is None else t,
        "seq": cmd.seq,
        "connected": cmd.connected,
        "roll": round(cmd.roll, 4),
        "pitch": round(cmd.pitch, 4),
        "yaw": round(cmd.yaw, 4),
        "throttle": round(cmd.throttle, 4),
        "autonomous": cmd.autonomous,
        "override": cmd.override,
        "deflection": round(cmd.deflection, 4),
        "latched": cmd.latched,
        "assist": cmd.assist,
    }
    if cmd.standoff_m is not None:
        msg["standoff_m"] = round(cmd.standoff_m, 1)
    return json.dumps(msg, separators=(",", ":")).encode()


def launch_msg(t: float | None = None, src: str = "tango") -> bytes:
    """Ask the pursuer to launch (it still needs the pilot's mode switch at GUIDED)."""
    return json.dumps({"v": SCHEMA_VERSION, "type": "launch", "src": src, "t": time.time() if t is None else t},
                      separators=(",", ":")).encode()


def parse_status(data: bytes) -> dict | None:
    """A `pursuer_status` reply from the drone, or None if the datagram is anything else."""
    try:
        m = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    return m if isinstance(m, dict) and m.get("type") == "pursuer_status" else None


class Link:
    def __init__(self, addr: tuple[str, int]):
        self.addr = addr
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)

    def send(self, data: bytes) -> None:
        try:
            self.sock.sendto(data, self.addr)
        except OSError:
            pass  # C2 not up yet; the next heartbeat retries

    def receive(self) -> list[bytes]:
        """Datagrams sent back to this socket (the pursuer replies to the sender's address)."""
        out = []
        while True:
            try:
                data, _ = self.sock.recvfrom(4096)
            except (BlockingIOError, OSError):
                return out
            out.append(data)

"""Fly ArduPilot's simulator (SITL) with your real Tango 2.

`tango sitl` reads the Tango 2 over USB (joystick mode) and sends its channels into
SITL's radio input (UDP 5501) 50 times a second, in the order the drone's own
Crossfire receiver gives the flight controller:

  1 roll   2 pitch   3 throttle   4 yaw   5 mode switch   7 kill switch

PWM is 1000..2000 us, centered at 1500. Pitch follows ArduPilot's convention: stick
forward LOWERS the pitch channel. The mode switch is sent as three positions (low
1000 / middle 1500 / high 2000), which with the chaser's FC setup are LOITER /
ALT_HOLD / GUIDED. The kill switch (channel 7, ArduPilot motor emergency stop) is
sent only if `kill` is mapped in the flight map; otherwise channel 7 stays off.

Unplugging the radio stops the stream, as switching off the real transmitter would.
"""
from __future__ import annotations

import socket
import struct
import time
from dataclasses import dataclass

from .controls import Reading
from .flight import FlightConfig, calibrated

SITL_RC = ("127.0.0.1", 5501)
RATE_HZ = 50
LOW, MID, HIGH = 1000, 1500, 2000
MODES = {LOW: "low (LOITER)", MID: "middle (ALT_HOLD)", HIGH: "high (GUIDED)"}


def _pwm(v: float) -> int:
    return int(round(MID + 500 * max(-1.0, min(1.0, v))))


def mode_position(reading: Reading, conf: FlightConfig) -> int:
    v = calibrated(reading, conf.mode)
    return LOW if v < -0.33 else (HIGH if v > 0.33 else MID)


def killed(reading: Reading, conf: FlightConfig) -> bool:
    if conf.kill is None:
        return False
    return calibrated(reading, conf.kill) > conf.kill_threshold


def channels(reading: Reading, conf: FlightConfig) -> list[int]:
    """16 RC channels for one Tango reading."""
    ch = [MID] * 16
    ch[0] = _pwm(calibrated(reading, conf.roll))
    ch[1] = _pwm(-calibrated(reading, conf.pitch))  # forward = low PWM
    ch[2] = int(round(LOW + 1000 * (calibrated(reading, conf.throttle) + 1.0) / 2.0))
    ch[3] = _pwm(calibrated(reading, conf.yaw))
    ch[4] = mode_position(reading, conf)
    ch[5] = LOW
    ch[6] = HIGH if killed(reading, conf) else LOW
    ch[7] = LOW
    return ch


def rc_packet(ch: list[int]) -> bytes:
    return struct.pack("<16H", *ch)


@dataclass
class _State:
    connected: bool | None = None
    mode: int | None = None
    kill: bool | None = None


def run(conf: FlightConfig, src, addr=SITL_RC, log=print, stop=lambda: False, sock=None) -> None:
    sock = sock or socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    st = _State()
    log(f"tango sitl: sending the Tango's channels to SITL at {addr[0]}:{addr[1]}")
    while not stop():
        r = src.read()
        if (r is not None) != st.connected:
            st.connected = r is not None
            log("tango sitl: radio " + (f"connected: {src.name}" if st.connected
                                        else "unplugged: no channels sent (like a radio switched off)"))
        if r is not None:
            ch = channels(r, conf)
            if ch[4] != st.mode:
                st.mode = ch[4]
                log(f"tango sitl: mode switch {MODES[ch[4]]}")
            if (ch[6] == HIGH) != st.kill:
                st.kill = ch[6] == HIGH
                log("tango sitl: KILL SWITCH ON (motors stop)" if st.kill else "tango sitl: kill switch off")
            try:
                sock.sendto(rc_packet(ch), addr)
            except OSError:
                pass
        time.sleep(1.0 / RATE_HZ)

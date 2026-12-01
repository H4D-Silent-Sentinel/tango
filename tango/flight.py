"""Flight sticks from a TBS Tango 2 in USB joystick mode.

This is the pursuer hand controller. It is separate from the ROAREE UI map
in default.json. Crossfire still carries the real sticks to the aircraft;
`tango fly` only reports stick position and whether autonomy is allowed.

A centered stick reads 0. Throttle is mapped from -1..1 onto 0..1
(-1 = idle). If stick deflection is at or above `breakout`, autonomy is
forced off so the pilot wins.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from .controls import Reading


@dataclass(frozen=True)
class Axis:
    axis: int
    invert: bool = False


@dataclass(frozen=True)
class FlightConfig:
    pursuer: tuple[str, int]
    roll: Axis
    pitch: Axis
    yaw: Axis
    throttle: Axis
    mode: Axis
    mode_threshold: float = 0.5
    breakout: float = 0.25


@dataclass(frozen=True)
class FlightCommand:
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    throttle: float = 0.0
    autonomous: bool = False
    override: bool = False
    deflection: float = 0.0
    connected: bool = False


def _axis(reading: Reading, spec: Axis) -> float:
    raw = reading.axes[spec.axis] if spec.axis < len(reading.axes) else 0.0
    value = max(-1.0, min(1.0, float(raw)))
    return -value if spec.invert else value


def _parse_axis(name: str, raw: dict) -> Axis:
    if "axis" not in raw:
        raise ValueError(f"{name}: needs an axis")
    return Axis(int(raw["axis"]), bool(raw.get("invert", False)))


def load(path: str | Path | None = None) -> FlightConfig:
    from .config import parse_addr

    text = Path(path).read_text() if path else files("tango").joinpath("flight.json").read_text()
    raw = json.loads(text)
    sticks = raw.get("sticks") or {}
    for name in ("roll", "pitch", "yaw", "throttle"):
        if name not in sticks:
            raise ValueError(f"sticks.{name} is required")
    mode = raw.get("mode")
    if not isinstance(mode, dict):
        raise ValueError("mode is required")
    return FlightConfig(
        pursuer=parse_addr(raw.get("pursuer", "127.0.0.1:47014"), default_port=47014),
        roll=_parse_axis("roll", sticks["roll"]),
        pitch=_parse_axis("pitch", sticks["pitch"]),
        yaw=_parse_axis("yaw", sticks["yaw"]),
        throttle=_parse_axis("throttle", sticks["throttle"]),
        mode=_parse_axis("mode", mode),
        mode_threshold=float(mode.get("threshold", 0.5)),
        breakout=float(raw.get("breakout", 0.25)),
    )


def command(reading: Reading | None, conf: FlightConfig) -> FlightCommand:
    """Map one joystick reading. None means the radio is unplugged."""
    if reading is None:
        return FlightCommand()
    roll = _axis(reading, conf.roll)
    pitch = _axis(reading, conf.pitch)
    yaw = _axis(reading, conf.yaw)
    throttle = max(0.0, min(1.0, (_axis(reading, conf.throttle) + 1.0) / 2.0))
    deflection = max(abs(roll), abs(pitch), abs(yaw))
    override = deflection >= conf.breakout
    autonomous = _axis(reading, conf.mode) > conf.mode_threshold and not override
    return FlightCommand(
        roll=roll,
        pitch=pitch,
        yaw=yaw,
        throttle=throttle,
        autonomous=autonomous,
        override=override,
        deflection=deflection,
        connected=True,
    )

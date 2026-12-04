"""Flight sticks from a TBS Tango 2 in USB joystick mode.

This is the pursuer hand controller. It is separate from the ROAREE UI map
in default.json. Crossfire still carries the real sticks to the aircraft;
`tango fly` reports stick position, whether autonomy is allowed, and the
standoff distance the pilot wants.

Sticks are calibrated per axis (center and endpoints, see `tango calibrate`),
then shaped with a deadzone and optional expo before they are sent.

Takeover rules (the pilot always wins):
  * roll, pitch or yaw at or past `breakout`, or throttle moved by `breakout`
    (on the same -1..1 scale) from where it was when autonomy armed, forces
    manual;
  * after a breakout autonomy stays off until the mode switch goes low and
    back high, so a stick correction is never followed by a surprise
    re-engage;
  * at start-up and after the radio is unplugged the switch must also be
    cycled before autonomy is allowed.

Yaw assist (optional `assist` switch): with the mode switch high and assist on,
the pilot flies forward, sideways and climb and the pursuer keeps yaw on the
target. Stick movement is flying here, not a breakout; pushing yaw past
`breakout` takes yaw back on that axis only. Turning assist off with the mode
switch still high hands back to the pilot and latches, like a breakout.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path

from .controls import Reading

USER_CONFIG = Path.home() / ".config" / "tango" / "flight.json"  # written by `tango calibrate`


@dataclass(frozen=True)
class Axis:
    axis: int
    invert: bool = False
    center: float = 0.0  # raw reading with the stick at rest
    low: float = -1.0  # raw reading at full low / left
    high: float = 1.0  # raw reading at full high / right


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
    deadzone: float = 0.03  # sticks inside this read 0 (after calibration)
    expo: float = 0.0  # 0 = linear, 1 = fully cubic; softer near center for fine aim
    standoff: Axis | None = None  # optional knob/slider for the distance to hold from the target
    standoff_min_m: float = 5.0
    standoff_max_m: float = 40.0
    assist: Axis | None = None  # optional 2-position yaw-assist switch
    assist_threshold: float = 0.5
    kill: Axis | None = None  # optional kill switch (used by `tango sitl`; on the aircraft it is RC channel 7)
    kill_threshold: float = 0.5
    launch_button: int | None = None  # optional launch button (tango fly sends a launch request per press)
    launch_axis: Axis | None = None  # ... or a spring-loaded switch axis
    launch_threshold: float = 0.5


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
    latched: bool = False  # manual held until the mode switch is cycled
    standoff_m: float | None = None
    seq: int = 0
    assist: bool = False  # yaw assist: pilot flies, pursuer holds yaw on the target


def launch_pressed(reading: Reading | None, conf: FlightConfig) -> bool:
    """Whether the mapped launch control is held right now."""
    if reading is None:
        return False
    if conf.launch_button is not None:
        return conf.launch_button < len(reading.buttons) and bool(reading.buttons[conf.launch_button])
    if conf.launch_axis is not None:
        return calibrated(reading, conf.launch_axis) > conf.launch_threshold
    return False


def calibrated(reading: Reading, spec: Axis) -> float:
    """Raw axis -> -1..1 using the axis' own center and endpoints."""
    raw = float(reading.axes[spec.axis]) if spec.axis < len(reading.axes) else spec.center
    if raw >= spec.center:
        value = (raw - spec.center) / max(spec.high - spec.center, 1e-6)
    else:
        value = (raw - spec.center) / max(spec.center - spec.low, 1e-6)
    value = max(-1.0, min(1.0, value))
    return -value if spec.invert else value


def shape(value: float, deadzone: float, expo: float) -> float:
    """Deadzone (rescaled so full stick is still 1) then expo."""
    mag = abs(value)
    if mag <= deadzone:
        return 0.0
    mag = min(1.0, (mag - deadzone) / max(1.0 - deadzone, 1e-6))
    mag = (1.0 - expo) * mag + expo * mag ** 3
    return mag if value > 0 else -mag


class FlightMapper:
    """Turns joystick readings into FlightCommands. Keeps the takeover latch."""

    def __init__(self, conf: FlightConfig):
        self.conf = conf
        self.latched = True  # the switch must be seen low before autonomy is allowed
        self.armed_throttle: float | None = None
        self.assisting = False
        self.seq = 0

    def update(self, reading: Reading | None) -> FlightCommand:
        self.seq += 1
        c = self.conf
        if reading is None:  # unplugged: manual, and re-arm only after a switch cycle
            self.latched, self.armed_throttle, self.assisting = True, None, False
            return FlightCommand(latched=True, seq=self.seq)
        roll, pitch, yaw = (calibrated(reading, a) for a in (c.roll, c.pitch, c.yaw))
        throttle = (calibrated(reading, c.throttle) + 1.0) / 2.0  # 0 = idle .. 1 = full
        switch_on = calibrated(reading, c.mode) > c.mode_threshold
        if not switch_on:
            self.latched, self.armed_throttle = False, None

        assist = switch_on and c.assist is not None and calibrated(reading, c.assist) > c.assist_threshold
        if assist:  # the pilot is flying: stick movement is not a breakout
            self.assisting, self.armed_throttle = True, None
            deflection = abs(yaw)
            override = deflection >= c.breakout  # yaw taken back on that axis only
            autonomous = False
        else:
            if self.assisting and switch_on:  # assist switched off: the pilot's aircraft
                self.latched = True
            self.assisting = False
            throttle_move = 0.0 if self.armed_throttle is None else abs(throttle - self.armed_throttle) * 2.0
            deflection = max(abs(roll), abs(pitch), abs(yaw), throttle_move)
            override = deflection >= c.breakout
            if switch_on and override:
                self.latched = True
            autonomous = switch_on and not self.latched
            if autonomous and self.armed_throttle is None:
                self.armed_throttle = throttle

        standoff = None
        if c.standoff is not None:
            frac = (calibrated(reading, c.standoff) + 1.0) / 2.0
            standoff = c.standoff_min_m + frac * (c.standoff_max_m - c.standoff_min_m)
        return FlightCommand(
            roll=shape(roll, c.deadzone, c.expo),
            pitch=shape(pitch, c.deadzone, c.expo),
            yaw=shape(yaw, c.deadzone, c.expo),
            throttle=max(0.0, min(1.0, throttle)),
            autonomous=autonomous,
            override=override,
            deflection=deflection,
            connected=True,
            latched=self.latched and switch_on and not assist,
            standoff_m=standoff,
            seq=self.seq,
            assist=assist,
        )


# -- config -------------------------------------------------------------------------------

def _parse_axis(name: str, raw: dict, calibration: dict) -> Axis:
    if "axis" not in raw:
        raise ValueError(f"{name}: needs an axis")
    idx = int(raw["axis"])
    cal = calibration.get(str(idx), {})
    axis = Axis(idx, bool(raw.get("invert", False)), float(cal.get("center", 0.0)),
                float(cal.get("low", -1.0)), float(cal.get("high", 1.0)))
    if not axis.low < axis.center < axis.high:
        raise ValueError(f"{name}: calibration needs low < center < high")
    return axis


def default_path() -> Path | None:
    """The user's calibrated config if `tango calibrate` wrote one, else the packaged default."""
    return USER_CONFIG if USER_CONFIG.exists() else None


def load_raw(path: str | Path | None = None) -> dict:
    return json.loads(Path(path).read_text() if path else files("tango").joinpath("flight.json").read_text())


def load(path: str | Path | None = None) -> FlightConfig:
    from .config import parse_addr

    raw = load_raw(path)
    sticks = raw.get("sticks") or {}
    for name in ("roll", "pitch", "yaw", "throttle"):
        if name not in sticks:
            raise ValueError(f"sticks.{name} is required")
    mode = raw.get("mode")
    if not isinstance(mode, dict):
        raise ValueError("mode is required")
    cal = raw.get("calibration") or {}
    standoff = raw.get("standoff")
    assist = raw.get("assist")
    kill = raw.get("kill")
    launch = raw.get("launch") if isinstance(raw.get("launch"), dict) else {}
    conf = FlightConfig(
        pursuer=parse_addr(raw.get("pursuer", "127.0.0.1:47014"), default_port=47014),
        roll=_parse_axis("roll", sticks["roll"], cal),
        pitch=_parse_axis("pitch", sticks["pitch"], cal),
        yaw=_parse_axis("yaw", sticks["yaw"], cal),
        throttle=_parse_axis("throttle", sticks["throttle"], cal),
        mode=_parse_axis("mode", mode, cal),
        mode_threshold=float(mode.get("threshold", 0.5)),
        breakout=float(raw.get("breakout", 0.25)),
        deadzone=float(raw.get("deadzone", 0.03)),
        expo=float(raw.get("expo", 0.0)),
        standoff=_parse_axis("standoff", standoff, cal) if isinstance(standoff, dict) else None,
        standoff_min_m=float((standoff or {}).get("min_m", 5.0)),
        standoff_max_m=float((standoff or {}).get("max_m", 40.0)),
        assist=_parse_axis("assist", assist, cal) if isinstance(assist, dict) else None,
        assist_threshold=float((assist or {}).get("threshold", 0.5)),
        kill=_parse_axis("kill", kill, cal) if isinstance(kill, dict) else None,
        kill_threshold=float((kill or {}).get("threshold", 0.5)),
        launch_button=int(launch["button"]) if "button" in launch else None,
        launch_axis=_parse_axis("launch", launch, cal) if "axis" in launch else None,
        launch_threshold=float(launch.get("threshold", 0.5)),
    )
    if not 0.0 <= conf.deadzone < 0.5 or not 0.0 <= conf.expo <= 1.0:
        raise ValueError("deadzone must be 0..0.5 and expo 0..1")
    if not 0.0 < conf.standoff_min_m < conf.standoff_max_m:
        raise ValueError("standoff needs 0 < min_m < max_m")
    return conf


def with_pursuer(conf: FlightConfig, addr: tuple[str, int]) -> FlightConfig:
    return replace(conf, pursuer=addr)


# -- calibration --------------------------------------------------------------------------

def calibrate(rest: list[Reading], sweep: list[Reading], centered: list[int], ranged: list[int],
              min_travel: float = 0.3) -> dict[str, dict]:
    """Build the `calibration` block from samples.

    rest:     readings with the sticks let go (spring-centered axes rest at center)
    sweep:    readings while every stick is moved to all its limits
    centered: axes that spring back to center (roll, pitch, yaw)
    ranged:   axes with no rest point (throttle, knobs): center is the midpoint
    """
    if not rest or not sweep:
        raise ValueError("no samples recorded; is the radio in USB joystick mode?")
    out = {}
    for idx in list(centered) + list(ranged):
        values = [r.axes[idx] for r in sweep if idx < len(r.axes)]
        if not values:
            raise ValueError(f"axis {idx} not reported by the controller")
        low, high = min(values), max(values)
        if idx in centered:
            resting = sorted(r.axes[idx] for r in rest if idx < len(r.axes))
            center = resting[len(resting) // 2]
        else:
            center = (low + high) / 2.0
        if high - center < min_travel or center - low < min_travel:
            raise ValueError(f"axis {idx} did not move through its range; sweep it to both ends")
        out[str(idx)] = {"center": round(center, 4), "low": round(low, 4), "high": round(high, 4)}
    return out

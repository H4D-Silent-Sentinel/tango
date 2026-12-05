"""tango: Tango 2 over USB -> named operator controls -> ROAREE.

  python -m tango                     # run with the built-in channel map
  python -m tango --config my.json    # run with your own map
  python -m tango probe               # show live axes and buttons, to build the map
  python -m tango fly                 # send flight sticks to the pursuer
  python -m tango calibrate           # record stick centers and endpoints for `fly`
  python -m tango sitl                # fly ArduPilot's simulator with the Tango (RC into UDP 5501)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import config as cfg
from . import flight
from .controls import Mapper
from .link import Link, control_msg, launch_msg, parse_status, state_msg, sticks_msg
from .source import JoystickSource

RATE_HZ = 100
FLY_HZ = 50
HEARTBEAT_S = 1.0
STATUS_EVERY_S = 1.0  # how often `fly` prints the pursuer's range and bearing
STATUS_STALE_S = 1.5


def probe(index: int) -> None:
    src = JoystickSource(index)
    print("Move each stick and flip each switch; note the axis or button that changes. Ctrl-C to stop.")
    while True:
        r = src.read()
        if r is None:
            print("\rno controller connected" + " " * 60, end="", flush=True)
        else:
            axes = " ".join(f"a{i}:{v:+.2f}" for i, v in enumerate(r.axes))
            btns = "".join("1" if b else "0" for b in r.buttons)
            print(f"\r{src.name}  {axes}  buttons {btns}   ", end="", flush=True)
        time.sleep(0.05)


def run(conf: cfg.Config, index: int, src=None, link=None, log=print, stop=lambda: False) -> None:
    src = src or JoystickSource(index)
    link = link or Link(conf.c2)
    mapper = Mapper(conf.controls)
    connected, next_hb = False, 0.0
    log(f"tango: sending to {conf.c2[0]}:{conf.c2[1]}")
    while not stop():
        r = src.read()
        now = time.time()
        if (r is not None) != connected:
            connected = r is not None
            log(f"tango: controller {'connected: ' + str(src.name) if connected else 'disconnected'}")
            link.send(state_msg(mapper.state, connected, now))
            next_hb = now + HEARTBEAT_S
        if r is not None:
            for name, value in mapper.update(r):
                log(f"tango: {name} = {value}")
                link.send(control_msg(name, value, now))
        if now >= next_hb:
            link.send(state_msg(mapper.state, connected, now))
            next_hb = now + HEARTBEAT_S
        time.sleep(1.0 / RATE_HZ)


def _fmt(value, fmt: str, unit: str = "") -> str:
    return "—" if value is None else format(value, fmt) + unit


class StatusView:
    """What the pursuer reports back: mode changes at once, range and bearing once a second."""

    def __init__(self, log=print):
        self.log = log
        self.last: dict | None = None
        self.heard = 0.0
        self.mode = None
        self.next_line = 0.0
        self.lost_logged = False

    def update(self, status: dict, now: float) -> None:
        self.last, self.heard, self.lost_logged = status, now, False
        mode = (status.get("mode"), status.get("reason"))
        if mode != self.mode:
            self.mode = mode
            self.log(f"tango fly: pursuer {mode[0]} ({mode[1]})")

    def tick(self, now: float) -> None:
        if self.last is None:
            return
        if now - self.heard > STATUS_STALE_S:
            if not self.lost_logged:
                self.log("tango fly: no status from the pursuer")
                self.lost_logged, self.mode = True, None
            return
        s = self.last
        if now >= self.next_line and (s.get("range_m") is not None or s.get("bearing_deg") is not None):
            self.log("tango fly: target range " + _fmt(s.get("range_m"), ".1f", " m")
                     + " (hold " + _fmt(s.get("standoff_m"), ".0f", " m") + ")"
                     + ", bearing " + _fmt(s.get("bearing_deg"), "+.0f", "°")
                     + ", elevation " + _fmt(s.get("elevation_deg"), "+.0f", "°")
                     + (f", yaw by {s['yaw_by']}" if s.get("yaw_by") else ""))
            self.next_line = now + STATUS_EVERY_S


def fly(conf: flight.FlightConfig, index: int, src=None, link=None, log=print, stop=lambda: False) -> None:
    """Send stick / mode reports to the pursuer and show what it reports back. Does not talk to ROAREE."""
    src = src or JoystickSource(index)
    link = link or Link(conf.pursuer)
    mapper = flight.FlightMapper(conf)
    view = StatusView(log)
    connected, state, launch_held = False, None, False
    log(f"tango fly: sending sticks to {conf.pursuer[0]}:{conf.pursuer[1]}")
    while not stop():
        reading = src.read()
        cmd = mapper.update(reading)
        now = time.time()
        held = flight.launch_pressed(reading, conf)
        if held and not launch_held:
            link.send(launch_msg(now))
            log("tango fly: LAUNCH pressed (the pursuer launches only with the mode switch at GUIDED)")
        launch_held = held
        if cmd.connected != connected:
            connected = cmd.connected
            log(f"tango fly: controller {'connected: ' + str(src.name) if connected else 'disconnected'}")
        new_state = "yaw assist: you fly, the pursuer holds yaw on the target" if cmd.assist else \
            "autonomy allowed" if cmd.autonomous else (
            "manual: flip the mode switch low and back high to re-arm" if cmd.latched else "manual")
        if connected and new_state != state:
            state = new_state
            log(f"tango fly: {state}")
        link.send(sticks_msg(cmd, now))
        receive = getattr(link, "receive", None)
        for data in (receive() if receive else []):
            status = parse_status(data)
            if status is not None:
                view.update(status, now)
        view.tick(now)
        time.sleep(1.0 / FLY_HZ)


def _collect(src, seconds: float, hz: float = 50.0, sleep=time.sleep) -> list:
    out = []
    for _ in range(max(1, int(seconds * hz))):
        r = src.read()
        if r is not None:
            out.append(r)
        sleep(1.0 / hz)
    return out


def calibrate(conf_path, index: int, out: Path, src=None, ask=input, log=print, sleep=time.sleep,
              rest_s: float = 2.0, sweep_s: float = 8.0) -> Path:
    """Record stick centers and endpoints and write a calibrated copy of the flight map."""
    raw = flight.load_raw(conf_path)
    conf = flight.load(conf_path)
    src = src or JoystickSource(index)
    ask("Let go of all the sticks (throttle can sit anywhere), then press Enter.")
    rest = _collect(src, rest_s, sleep=sleep)
    ask("Press Enter, then move every stick" + (" and the standoff knob" if conf.standoff else "")
        + f" to all its limits for {sweep_s:.0f} s.")
    sweep = _collect(src, sweep_s, sleep=sleep)
    ranged = [conf.throttle.axis] + ([conf.standoff.axis] if conf.standoff else [])
    raw["calibration"] = flight.calibrate(rest, sweep, [conf.roll.axis, conf.pitch.axis, conf.yaw.axis], ranged)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw, indent=2) + "\n")
    for idx, c in raw["calibration"].items():
        log(f"axis {idx}: center {c['center']:+.3f}, range {c['low']:+.3f} .. {c['high']:+.3f}")
    log(f"saved {out}; `tango fly` uses it automatically" if out == flight.USER_CONFIG
        else f"saved {out}; run `tango fly --flight-config {out}`")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="tango", description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?", choices=["run", "probe", "fly", "calibrate", "sitl"], default="run")
    ap.add_argument("--config", help="channel map JSON (default: tango/default.json)")
    ap.add_argument("--c2", help="C2 address host[:port], overrides the config")
    ap.add_argument("--flight-config", help="flight channel map JSON (default: ~/.config/tango/flight.json "
                                                "if `tango calibrate` wrote one, else tango/flight.json)")
    ap.add_argument("--out", help="where `calibrate` writes (default ~/.config/tango/flight.json)")
    ap.add_argument("--pursuer", help="pursuer address host[:port] for `fly` (default 127.0.0.1:47014)")
    ap.add_argument("--index", type=int, default=0, help="which joystick, if several are plugged in")
    ap.add_argument("--sitl", help="SITL radio input host[:port] for `sitl` (default 127.0.0.1:5501)")
    a = ap.parse_args(argv)
    try:
        if a.command == "probe":
            return probe(a.index)
        flight_path = a.flight_config or flight.default_path()
        if a.command == "calibrate":
            calibrate(flight_path, a.index, Path(a.out).expanduser() if a.out else flight.USER_CONFIG)
            return
        if a.command == "sitl":
            from . import sitl
            fconf = flight.load(flight_path)
            addr = cfg.parse_addr(a.sitl, default_port=5501) if a.sitl else sitl.SITL_RC
            print(f"tango sitl: flight map {flight_path or 'built-in (uncalibrated)'}")
            return sitl.run(fconf, JoystickSource(a.index), addr)
        if a.command == "fly":
            fconf = flight.load(flight_path)
            if a.pursuer:
                fconf = flight.with_pursuer(fconf, cfg.parse_addr(a.pursuer, default_port=47014))
            print(f"tango fly: flight map {flight_path or 'built-in (uncalibrated)'}")
            return fly(fconf, a.index)
        conf = cfg.load(a.config)
        if a.c2:
            conf = cfg.Config(cfg.parse_addr(a.c2), conf.controls)
        run(conf, a.index)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()

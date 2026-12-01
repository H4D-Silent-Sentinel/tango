"""tango: Tango 2 over USB -> named operator controls -> ROAREE.

  python -m tango                     # run with the built-in channel map
  python -m tango --config my.json    # run with your own map
  python -m tango probe               # show live axes and buttons, to build the map
  python -m tango fly                  # send flight sticks to the pursuer
"""
from __future__ import annotations

import argparse
import sys
import time

from . import config as cfg
from . import flight
from .controls import Mapper
from .link import Link, control_msg, state_msg, sticks_msg
from .source import JoystickSource

RATE_HZ = 100
FLY_HZ = 50
HEARTBEAT_S = 1.0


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


def fly(conf: flight.FlightConfig, index: int, src=None, link=None, log=print, stop=lambda: False) -> None:
    """Send stick / mode reports to the pursuer. Does not talk to ROAREE."""
    src = src or JoystickSource(index)
    link = link or Link(conf.pursuer)
    connected = False
    log(f"tango fly: sending sticks to {conf.pursuer[0]}:{conf.pursuer[1]}")
    while not stop():
        reading = src.read()
        cmd = flight.command(reading, conf)
        if cmd.connected != connected:
            connected = cmd.connected
            log(f"tango fly: controller {'connected: ' + str(src.name) if connected else 'disconnected'}")
        link.send(sticks_msg(cmd))
        time.sleep(1.0 / FLY_HZ)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="tango", description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?", choices=["run", "probe", "fly"], default="run")
    ap.add_argument("--config", help="channel map JSON (default: tango/default.json)")
    ap.add_argument("--c2", help="C2 address host[:port], overrides the config")
    ap.add_argument("--flight-config", help="flight channel map JSON (default: tango/flight.json)")
    ap.add_argument("--pursuer", help="pursuer address host[:port] for `fly` (default 127.0.0.1:47014)")
    ap.add_argument("--index", type=int, default=0, help="which joystick, if several are plugged in")
    a = ap.parse_args(argv)
    try:
        if a.command == "probe":
            return probe(a.index)
        if a.command == "fly":
            fconf = flight.load(a.flight_config)
            if a.pursuer:
                fconf = flight.FlightConfig(
                    pursuer=cfg.parse_addr(a.pursuer, default_port=47014),
                    roll=fconf.roll, pitch=fconf.pitch, yaw=fconf.yaw, throttle=fconf.throttle,
                    mode=fconf.mode, mode_threshold=fconf.mode_threshold, breakout=fconf.breakout,
                )
            return fly(fconf, a.index)
        conf = cfg.load(a.config)
        if a.c2:
            conf = cfg.Config(cfg.parse_addr(a.c2), conf.controls)
        run(conf, a.index)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()

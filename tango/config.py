"""Channel map: which controller axis or button drives which named control.

Control types:
  switch  on/off while held (2-position switch, or a channel that stays high)
  button  momentary; one event per press
  step    stick flick; one event of +1 or -1 per flick past the threshold
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

TYPES = ("switch", "button", "step")


@dataclass(frozen=True)
class Control:
    name: str
    type: str
    axis: int | None = None
    button: int | None = None
    invert: bool = False
    threshold: float = 0.5  # switch/button on above this (axis -1..1); step fires past ±this


@dataclass(frozen=True)
class Config:
    c2: tuple[str, int]
    controls: tuple[Control, ...]


def parse_addr(s: str, default_port: int = 47013) -> tuple[str, int]:
    host, _, port = s.rpartition(":") if ":" in s else (s, "", "")
    return host or "127.0.0.1", int(port) if port else default_port


def load(path: str | Path | None = None) -> Config:
    raw = json.loads(Path(path).read_text() if path else files("tango").joinpath("default.json").read_text())
    controls = []
    for name, c in raw["controls"].items():
        if c.get("type") not in TYPES:
            raise ValueError(f"{name}: type must be one of {TYPES}")
        if (c.get("axis") is None) == (c.get("button") is None):
            raise ValueError(f"{name}: give exactly one of axis or button")
        if c["type"] == "step" and c.get("axis") is None:
            raise ValueError(f"{name}: step controls need an axis")
        controls.append(Control(name, c["type"], c.get("axis"), c.get("button"), bool(c.get("invert", False)),
                                float(c.get("threshold", 0.6 if c["type"] == "step" else 0.5))))
    return Config(parse_addr(raw.get("c2", "127.0.0.1:47013")), tuple(controls))

"""Turns raw controller readings into named control state and events."""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import Control


@dataclass
class Reading:
    axes: list[float] = field(default_factory=list)      # -1..1
    buttons: list[bool] = field(default_factory=list)


class Mapper:
    """Feed readings in; get back events for what changed."""

    RELEASE = 0.3  # a step control re-arms once the stick is back inside ±this

    def __init__(self, controls: tuple[Control, ...]):
        self.controls = controls
        self.state: dict[str, bool] = {c.name: False for c in controls if c.type == "switch"}
        self._held: dict[str, bool] = {}
        self._step_ready: dict[str, bool] = {c.name: True for c in controls if c.type == "step"}

    @staticmethod
    def _value(c: Control, r: Reading) -> float:
        if c.axis is not None:
            v = r.axes[c.axis] if c.axis < len(r.axes) else 0.0
        else:
            v = 1.0 if c.button < len(r.buttons) and r.buttons[c.button] else -1.0
        return -v if c.invert else v

    def update(self, r: Reading) -> list[tuple[str, object]]:
        """Returns [(name, value)]: switches -> bool on change, buttons -> True per press, steps -> ±1."""
        out = []
        for c in self.controls:
            v = self._value(c, r)
            if c.type == "switch":
                on = v > c.threshold
                if on != self.state[c.name]:
                    self.state[c.name] = on
                    out.append((c.name, on))
            elif c.type == "button":
                on = v > c.threshold
                if on and not self._held.get(c.name, False):
                    out.append((c.name, True))
                self._held[c.name] = on
            else:  # step
                if self._step_ready[c.name] and abs(v) > c.threshold:
                    self._step_ready[c.name] = False
                    out.append((c.name, 1 if v > 0 else -1))
                elif abs(v) < self.RELEASE:
                    self._step_ready[c.name] = True
        return out

"""Controller input. JoystickSource reads a USB joystick (the Tango 2 in USB joystick mode) via SDL."""
from __future__ import annotations

import os

from .controls import Reading


class JoystickSource:
    def __init__(self, index: int = 0):
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
        import pygame
        self.pg = pygame
        pygame.display.init()  # SDL needs the video subsystem for device events on macOS
        pygame.joystick.init()
        self.index = index
        self.js = None

    @property
    def name(self) -> str | None:
        return self.js.get_name() if self.js else None

    def read(self) -> Reading | None:
        """Latest reading, or None while no controller is plugged in."""
        pg = self.pg
        for e in pg.event.get():
            if e.type == pg.JOYDEVICEREMOVED and self.js and e.instance_id == self.js.get_instance_id():
                self.js = None
        if self.js is None:
            if pg.joystick.get_count() <= self.index:
                return None
            self.js = pg.joystick.Joystick(self.index)
            self.js.init()
        return Reading([self.js.get_axis(i) for i in range(self.js.get_numaxes())],
                       [bool(self.js.get_button(i)) for i in range(self.js.get_numbuttons())])

import json

from tango.controls import Reading
from tango.flight import FlightConfig, Axis, command
from tango.link import sticks_msg


def conf():
    return FlightConfig(
        pursuer=("127.0.0.1", 47014),
        roll=Axis(0),
        pitch=Axis(1, invert=True),
        yaw=Axis(3),
        throttle=Axis(2),
        mode=Axis(4),
        mode_threshold=0.5,
        breakout=0.25,
    )


def reading(axes):
    return Reading(axes, [])


def test_unplugged_is_manual():
    cmd = command(None, conf())
    assert cmd.connected is False
    assert cmd.autonomous is False


def test_centered_sticks_mode_low_stay_manual():
    cmd = command(reading([0, 0, -1, 0, -1]), conf())
    assert cmd.roll == 0
    assert cmd.throttle == 0
    assert cmd.autonomous is False
    assert cmd.override is False


def test_mode_switch_allows_autonomy_until_a_stick_breaks_out():
    armed = command(reading([0, 0, 0, 0, 1]), conf())
    assert armed.autonomous is True
    assert armed.override is False
    yanked = command(reading([0.8, 0, 0, 0, 1]), conf())
    assert yanked.override is True
    assert yanked.autonomous is False


def test_sticks_message_is_a_separate_type_from_c2_controls():
    raw = json.loads(sticks_msg(command(reading([0, 0, 0, 0, 1]), conf())))
    assert raw["type"] == "sticks"
    assert raw["autonomous"] is True
    assert "name" not in raw

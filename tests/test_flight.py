import json

import pytest

from tango import flight
from tango.__main__ import StatusView, calibrate, fly
from tango.controls import Reading
from tango.flight import Axis, FlightConfig, FlightMapper, shape
from tango.link import parse_status, sticks_msg


def conf(**over):
    base = dict(
        pursuer=("127.0.0.1", 47014),
        roll=Axis(0), pitch=Axis(1, invert=True), yaw=Axis(3), throttle=Axis(2), mode=Axis(4),
        mode_threshold=0.5, breakout=0.25, deadzone=0.03, expo=0.0,
    )
    base.update(over)
    return FlightConfig(**base)


def r(roll=0.0, pitch=0.0, throttle=-1.0, yaw=0.0, mode=-1.0, extra=0.0):
    return Reading([roll, pitch, throttle, yaw, mode, extra], [])


def armed(m: FlightMapper, **kw):
    """Switch low then high, as the pilot does to allow autonomy."""
    m.update(r(mode=-1.0, **kw))
    return m.update(r(mode=1.0, **kw))


def test_unplugged_is_manual():
    cmd = FlightMapper(conf()).update(None)
    assert cmd.connected is False and cmd.autonomous is False


def test_switch_already_high_at_start_must_be_cycled():
    m = FlightMapper(conf())
    first = m.update(r(mode=1.0))
    assert first.autonomous is False and first.latched is True
    assert armed(m).autonomous is True


def test_breakout_holds_manual_until_switch_is_cycled():
    m = FlightMapper(conf())
    assert armed(m).autonomous is True
    yanked = m.update(r(roll=0.8, mode=1.0))
    assert yanked.override and not yanked.autonomous
    released = m.update(r(roll=0.0, mode=1.0))
    assert released.autonomous is False and released.latched is True  # no surprise re-engage
    assert armed(m).autonomous is True


def test_throttle_move_from_armed_position_is_a_breakout():
    m = FlightMapper(conf())
    assert armed(m, throttle=0.0).autonomous is True  # throttle mid when armed
    small = m.update(r(throttle=0.1, mode=1.0))  # 0.05 of travel -> 0.1 on the stick scale
    assert small.autonomous is True
    big = m.update(r(throttle=0.4, mode=1.0))  # 0.2 of travel -> 0.4
    assert big.override and not big.autonomous


def test_unplug_requires_a_switch_cycle_after_reconnect():
    m = FlightMapper(conf())
    assert armed(m).autonomous
    m.update(None)
    assert m.update(r(mode=1.0)).autonomous is False


def test_calibration_centers_an_offset_stick():
    m = FlightMapper(conf(roll=Axis(0, center=0.06, low=-0.9, high=0.95)))
    assert m.update(r(roll=0.06)).roll == 0.0
    assert m.update(r(roll=0.95)).roll == pytest.approx(1.0)
    assert m.update(r(roll=-0.9)).roll == pytest.approx(-1.0)


def test_deadzone_and_expo_shape():
    assert shape(0.02, 0.03, 0.0) == 0.0
    assert shape(1.0, 0.03, 0.5) == pytest.approx(1.0)
    assert 0 < shape(0.3, 0.03, 0.5) < shape(0.3, 0.03, 0.0)
    assert shape(-0.5, 0.03, 0.0) == -shape(0.5, 0.03, 0.0)


def test_standoff_knob_maps_to_meters():
    m = FlightMapper(conf(standoff=Axis(5), standoff_min_m=5.0, standoff_max_m=45.0))
    assert m.update(r(extra=-1.0)).standoff_m == pytest.approx(5.0)
    assert m.update(r(extra=0.0)).standoff_m == pytest.approx(25.0)
    assert FlightMapper(conf()).update(r()).standoff_m is None


def test_sticks_message_has_seq_and_is_a_separate_type():
    m = FlightMapper(conf(standoff=Axis(5)))
    a, b = m.update(r()), m.update(r())
    raw = json.loads(sticks_msg(b))
    assert raw["type"] == "sticks" and "name" not in raw
    assert raw["seq"] == json.loads(sticks_msg(a))["seq"] + 1
    assert "standoff_m" in raw and "latched" in raw


def test_calibrate_from_samples():
    rest = [Reading([0.05, -0.02, 0.3, 0.01, -1.0], [])] * 5
    sweep = [Reading([v, -v, v, v * 0.9, -1.0], []) for v in (-0.95, 0.0, 0.97)]
    cal = flight.calibrate(rest, sweep, centered=[0, 1, 3], ranged=[2])
    assert cal["0"]["center"] == 0.05 and cal["0"]["low"] == -0.95 and cal["0"]["high"] == 0.97
    assert cal["2"]["center"] == pytest.approx(0.01)  # throttle has no rest point: midpoint


def test_calibrate_rejects_a_stick_that_never_moved():
    rest = [Reading([0.0] * 5, [])]
    sweep = [Reading([0.0, v, v, v, 0.0], []) for v in (-1.0, 1.0)]
    with pytest.raises(ValueError, match="axis 0"):
        flight.calibrate(rest, sweep, centered=[0, 1, 3], ranged=[2])


def test_calibrate_command_writes_a_loadable_map(tmp_path):
    samples = iter([Reading([0.04, 0.0, 0.0, 0.0, -1.0], [])] * 4
                   + [Reading([v, v, v, v, -1.0], []) for v in (-1.0, 1.0)] * 8)

    class Src:
        name = "TBS Tango 2"
        def read(self):
            return next(samples, Reading([0.0] * 5, []))

    out = calibrate(None, 0, tmp_path / "flight.json", src=Src(), ask=lambda *_: "", log=lambda *_: None,
                    sleep=lambda *_: None, rest_s=0.08, sweep_s=0.32)
    loaded = flight.load(out)
    assert loaded.roll.center == pytest.approx(0.04)


def test_config_rejects_bad_calibration(tmp_path):
    raw = flight.load_raw()
    raw["calibration"] = {"0": {"center": 0.9, "low": -1, "high": 0.5}}
    p = tmp_path / "f.json"
    p.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        flight.load(p)


def test_fly_reports_pursuer_status():
    logs, sent = [], []
    status = json.dumps({"type": "pursuer_status", "mode": "autonomous", "reason": "tracking",
                         "range_m": 14.2, "standoff_m": 15, "bearing_deg": 3.0, "elevation_deg": -1.0}).encode()

    class Src:
        name = "TBS Tango 2"
        def read(self):
            return r()

    class Link:
        def send(self, d):
            sent.append(json.loads(d))
        def receive(self):
            return [status, b"junk"]

    n = iter(range(3))
    fly(conf(), 0, src=Src(), link=Link(), log=logs.append, stop=lambda: next(n, None) is None)
    assert sent and all(m["type"] == "sticks" for m in sent)
    assert any("pursuer autonomous (tracking)" in line for line in logs)
    assert any("range 14.2 m" in line and "bearing +3°" in line for line in logs)


def test_status_view_reports_loss_once():
    logs = []
    v = StatusView(logs.append)
    v.update({"mode": "manual", "reason": "switch_manual"}, 0.0)
    v.tick(5.0)
    v.tick(6.0)
    assert sum("no status" in line for line in logs) == 1
    assert parse_status(b'{"type":"sticks"}') is None


def ra(assist=1.0, **kw):
    """Reading with the assist switch on axis 6."""
    base = r(**kw)
    return Reading(base.axes + [assist], [])


def test_assist_lets_the_pilot_fly_without_breaking_out():
    m = FlightMapper(conf(assist=Axis(6)))
    m.update(ra(assist=-1.0, mode=-1.0))
    cmd = m.update(ra(mode=1.0, pitch=-0.8, roll=0.6, throttle=0.5))  # pitch axis inverted: -0.8 = forward
    assert cmd.assist and not cmd.autonomous and not cmd.latched
    assert cmd.pitch > 0.7 and cmd.roll > 0.5 and not cmd.override
    assert m.update(ra(mode=1.0, yaw=0.6)).override  # yaw taken back on that axis
    assert m.update(ra(mode=1.0)).assist  # still assisting


def test_assist_off_with_switch_high_hands_back_and_latches():
    m = FlightMapper(conf(assist=Axis(6)))
    m.update(ra(assist=-1.0, mode=-1.0))
    assert m.update(ra(mode=1.0)).assist
    off = m.update(ra(assist=-1.0, mode=1.0))
    assert not off.assist and not off.autonomous and off.latched
    m.update(ra(assist=-1.0, mode=-1.0))
    assert m.update(ra(assist=-1.0, mode=1.0)).autonomous  # full autonomy only after a switch cycle


def test_assist_needs_the_mode_switch_high():
    m = FlightMapper(conf(assist=Axis(6)))
    assert not m.update(ra(mode=-1.0)).assist
    assert json.loads(sticks_msg(m.update(ra(mode=1.0))))["assist"] is True


def test_launch_button_sends_one_request_per_press():
    sent, logs = [], []
    presses = iter([Reading([0.0] * 6, [False]), Reading([0.0] * 6, [True]), Reading([0.0] * 6, [True]),
                    Reading([0.0] * 6, [False]), Reading([0.0] * 6, [True])])

    class Src:
        name = "TBS Tango 2"
        def read(self):
            return next(presses, Reading([0.0] * 6, [False]))

    class Link:
        def send(self, d):
            sent.append(json.loads(d))

    n = iter(range(5))
    fly(conf(launch_button=0), 0, src=Src(), link=Link(), log=logs.append, stop=lambda: next(n, None) is None)
    assert [m["type"] for m in sent].count("launch") == 2
    assert flight.load().launch_button is None  # off unless mapped

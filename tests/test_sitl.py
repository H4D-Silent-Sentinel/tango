import struct

from tango.controls import Reading
from tango.flight import Axis, FlightConfig
from tango.sitl import HIGH, LOW, MID, channels, rc_packet, run


def conf(**over):
    base = dict(pursuer=("127.0.0.1", 47014), roll=Axis(0), pitch=Axis(1, invert=True), yaw=Axis(3),
                throttle=Axis(2), mode=Axis(4))
    base.update(over)
    return FlightConfig(**base)


def r(roll=0.0, pitch=0.0, throttle=-1.0, yaw=0.0, mode=-1.0, kill=-1.0):
    return Reading([roll, pitch, throttle, yaw, mode, kill], [])


def test_centered_sticks_and_idle_throttle():
    ch = channels(r(), conf())
    assert ch[:4] == [MID, MID, LOW, MID] and ch[4] == LOW and ch[6] == LOW and len(ch) == 16


def test_ardupilot_stick_conventions():
    ch = channels(r(roll=1.0, pitch=-1.0, yaw=-0.5, throttle=1.0), conf())  # raw pitch -1 = stick forward
    assert ch[0] == HIGH  # roll right = high
    assert ch[1] == LOW  # pitch forward = LOW PWM (ArduPilot convention)
    assert ch[2] == HIGH and ch[3] == 1250


def test_three_position_mode_switch():
    assert [channels(r(mode=v), conf())[4] for v in (-1.0, 0.0, 1.0)] == [LOW, MID, HIGH]


def test_kill_switch_only_when_mapped():
    assert channels(r(kill=1.0), conf())[6] == LOW
    assert channels(r(kill=1.0), conf(kill=Axis(5)))[6] == HIGH


def test_run_sends_packets_and_stops_when_unplugged():
    sent, logs = [], []
    readings = iter([r(mode=1.0), r(mode=1.0), None])

    class Src:
        name = "TBS Tango 2"
        def read(self):
            return next(readings, None)

    class Sock:
        def sendto(self, data, addr):
            sent.append(struct.unpack("<16H", data))

    n = iter(range(3))
    run(conf(), Src(), sock=Sock(), log=logs.append, stop=lambda: next(n, None) is None)
    assert len(sent) == 2 and sent[0][4] == HIGH
    assert any("high (GUIDED)" in x for x in logs) and any("unplugged" in x for x in logs)
    assert rc_packet([MID] * 16) == struct.pack("<16H", *([MID] * 16))

import json

from tango import config as cfg
from tango.__main__ import run
from tango.controls import Mapper, Reading


def mapper():
    return Mapper(cfg.load().controls)


def axes(**kv):
    a = [0.0] * 8
    for k, v in kv.items():
        a[int(k[1:])] = v
    return Reading(a, [False] * 4)


def test_switch_reports_changes_only():
    m = mapper()
    assert m.update(axes(a5=1.0)) == [("mute_radar", True)]
    assert m.update(axes(a5=1.0)) == []
    assert m.update(axes(a5=-1.0)) == [("mute_radar", False)]


def test_step_fires_once_per_flick():
    m = mapper()
    assert m.update(axes(a0=0.9)) == [("track_select", 1)]
    assert m.update(axes(a0=1.0)) == []
    m.update(axes(a0=0.0))
    assert m.update(axes(a0=-0.9)) == [("track_select", -1)]


def test_button_fires_on_press():
    m = mapper()
    r = Reading([0.0] * 8, [True, False])
    assert m.update(r) == [("node_toggle", True)]
    assert m.update(r) == []


def test_config_rejects_bad_maps(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"controls": {"x": {"type": "step", "button": 1}}}))
    try:
        cfg.load(p)
    except ValueError:
        return
    raise AssertionError("step on a button must be rejected")


def test_run_sends_changes_and_heartbeat():
    readings = iter([None, axes(a4=1.0), axes(a4=1.0)])
    sent = []

    class Src:
        name = "TBS Tango 2"
        def read(self):
            return next(readings, None)

    class Link:
        def send(self, d):
            sent.append(json.loads(d))

    n = iter(range(4))
    run(cfg.load(), 0, src=Src(), link=Link(), log=lambda *_: None, stop=lambda: next(n, None) is None)
    kinds = [(m["type"], m.get("name"), m.get("connected")) for m in sent]
    assert ("control", "mute_acoustic", None) in kinds
    assert any(k[0] == "controls" for k in kinds)

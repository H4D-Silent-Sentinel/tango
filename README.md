# tango

Hand controller for [ROAREE](https://github.com/H4D-Silent-Sentinel/roaree), the Silent Sentinel C2. A TBS Tango 2 plugged into the C2 laptop over USB acts as a joystick; `tango` reads it and sends named controls to ROAREE over UDP (port 47013).

## Requirements

- Python 3.10 or newer. Check with `python3 --version`. All dependencies have prebuilt packages for 3.10–3.14 on macOS, Windows and Linux. The `python3` that comes with macOS (Xcode command-line tools) is 3.9 and will not work; install a current Python from python.org or Homebrew.
- git: the install command fetches from GitHub.

## Setup

1. On the Tango 2: plug in USB-C and choose **USB Joystick (HID)** when it asks.
2. Install: `pip install git+https://github.com/H4D-Silent-Sentinel/tango.git`
3. Check the channel map: `tango probe`. Move each stick and flip each switch and note which axis or button changes. If it differs from the table below, copy `tango/default.json`, edit it, and run with `--config`.
4. Run: `tango` (ROAREE on the same laptop) or `tango --c2 192.168.1.20` (another machine).

## Controls

| Control | Default input | Type | Effect in ROAREE |
|---|---|---|---|
| `track_select` | right stick left/right (axis 0) | flick | focus the next or previous track on the dashboard |
| `node_select` | left stick left/right (axis 3) | flick | select the next or previous listening node |
| `node_toggle` | button 0 | press | ignore or restore the selected node |
| `mute_acoustic` | switch, axis 4 | on/off | acoustic reports not fused while on |
| `mute_radar` | switch, axis 5 | on/off | radar reports not fused while on |
| `mute_camera` | switch, axis 6 | on/off | camera reports not fused while on |
| `tak_out` | switch, axis 7 | on/off | CoT output to TAK |

Axis numbers depend on the radio's mixer setup; `tango probe` shows the real ones.

## Messages

One JSON object per UDP datagram:

```
{"v":1,"type":"control","src":"tango","t":...,"name":"mute_radar","value":true}   on each change
{"v":1,"type":"controls","src":"tango","t":...,"connected":true,"state":{...}}    once a second
```

`connected` is false while the radio is unplugged. ROAREE shows the controller as lost if the heartbeat stops for 2.5 s, and uses `state` to match the physical switch positions.

## Tests

`pip install -e '.[dev]' && pytest`

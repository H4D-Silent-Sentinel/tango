# tango

Hand controller for [ROAREE](https://github.com/H4D-Silent-Sentinel/roaree), the Silent Sentinel C2. Reads a TBS Tango 2 in USB joystick mode and sends operator controls to ROAREE over UDP.

## Requirements

- Python 3.10 or newer (`python3 --version`). Dependencies have prebuilt packages for 3.10–3.14 on macOS, Windows and Linux. The `python3` bundled with the macOS command-line tools is 3.9 and is not supported.
- git. The install fetches from GitHub.
- TBS Tango 2 connected over USB-C, set to **USB Joystick (HID)**.

## Installation

```sh
pip install git+https://github.com/H4D-Silent-Sentinel/tango.git
```

## Usage

```sh
tango probe                    # display live axes and buttons
tango                          # send to ROAREE on this machine (127.0.0.1:47013)
tango --c2 192.168.1.20        # send to ROAREE on another host
tango --config my-map.json     # use a custom channel map
tango fly                      # flight sticks + mode switch to the pursuer (127.0.0.1:47014)
tango fly --pursuer 10.0.0.8   # same, aimed at the on-drone computer
```

| Option | Description |
|---|---|
| `--c2 HOST[:PORT]` | ROAREE address. Default `127.0.0.1:47013`. |
| `--config FILE` | Channel map JSON. Default `tango/default.json`. |
| `--index N` | Joystick index when more than one is connected. Default 0. |

## Channel map

Axis numbers depend on the radio's mixer configuration. Confirm them with `tango probe` and edit a copy of `tango/default.json` if they differ.

| Control | Default input | Type | Effect in ROAREE |
|---|---|---|---|
| `track_select` | axis 0 | step | Select the next or previous track |
| `node_select` | axis 3 | step | Select the next or previous listening node |
| `node_toggle` | button 0 | button | Ignore or restore the selected node |
| `mute_acoustic` | axis 4 | switch | Acoustic reports not fused while on |
| `mute_radar` | axis 5 | switch | Radar reports not fused while on |
| `mute_camera` | axis 6 | switch | Camera reports not fused while on |
| `tak_out` | axis 7 | switch | CoT output to TAK on or off |

Control types:

- `switch`: on above `threshold` (default 0.5); an event is sent on each change.
- `button`: one event per press.
- `step`: one event of +1 or −1 when the stick passes ±`threshold` (default 0.6); re-armed when it returns inside ±0.3.

Each entry takes exactly one of `axis` or `button`, plus optional `invert` and `threshold`.

## Protocol

One JSON object per UDP datagram, default port 47013.

```
{"v":1,"type":"control","src":"tango","t":...,"name":"mute_radar","value":true}
{"v":1,"type":"controls","src":"tango","t":...,"connected":true,"state":{...}}
```

| Message | Sent | Content |
|---|---|---|
| `control` | on each change | Control name and value |
| `controls` | 1 Hz, and on connect or disconnect | `connected` flag and all switch positions |

ROAREE reports the controller lost after 2.5 s without a message or when `connected` is false, and applies `state` so its mute and TAK settings match the switch positions.

`tango` (the C2 map) and `tango fly` (the pursuer map) are separate processes and separate ports. ROAREE only listens on 47013, so stick reports never change mute or track selection.

## Flight controller (`tango fly`)

`tango fly` is the hand controller for the pursuing drone. It reads the same USB joystick and sends continuous sticks plus the manual/autonomous switch to the pursuer on UDP 47014. It does not drive motors. The Tango 2's Crossfire link still goes straight to the receiver on the aircraft, and that path wins in the air.

Confirm axis numbers with `tango probe`, then edit a copy of `tango/flight.json` if the defaults do not match the radio.

| Field | Default | Meaning |
|---|---|---|
| `sticks.roll` | axis 0 | −1..1 |
| `sticks.pitch` | axis 1, inverted | −1..1 |
| `sticks.throttle` | axis 2 | axis −1..1 mapped to throttle 0..1 |
| `sticks.yaw` | axis 3 | −1..1 |
| `mode` | axis 4, threshold 0.5 | high allows autonomous pursuit |
| `breakout` | 0.25 | stick deflection at or above this forces manual |

```
{"v":1,"type":"sticks","src":"tango","t":...,"connected":true,
 "roll":0.0,"pitch":0.0,"yaw":0.0,"throttle":0.5,
 "autonomous":false,"override":false,"deflection":0.0}
```

`autonomous` is true only while the mode switch is high and no stick has broken out. `override` is true when roll, pitch, or yaw deflection reaches `breakout`. An unplugged radio sends `connected: false` and `autonomous: false`.

## Tests

```sh
pip install -e ".[dev]"
pytest
```

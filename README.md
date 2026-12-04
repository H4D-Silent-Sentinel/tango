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
tango calibrate                # record stick centers and endpoints (once per radio)
tango fly                      # flight sticks + mode switch to the pursuer (127.0.0.1:47014)
tango fly --pursuer 10.0.0.8   # same, aimed at the on-drone computer
tango sitl                     # fly ArduPilot's simulator with the Tango (RC into UDP 5501)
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

`tango fly` is the hand controller for the pursuing drone. It reads the same USB joystick and sends continuous sticks, the manual/autonomous switch and the pilot's standoff distance to the pursuer on UDP 47014, and prints what the pursuer reports back. It does not drive motors. The Tango 2's Crossfire link still goes straight to the receiver on the aircraft, and that path wins in the air.

Confirm axis numbers with `tango probe`, then edit a copy of `tango/flight.json` if the defaults do not match the radio.

### Calibration

```sh
tango calibrate
```

Let go of the sticks and press Enter, then move every stick to all its limits for 8 seconds. Each stick's resting center and endpoints are saved to `~/.config/tango/flight.json`, which `tango fly` then uses automatically (`--out FILE` to write elsewhere, `--flight-config FILE` to use it). Without calibration a stick that rests slightly off center reads as a small constant input.

### Flight map

| Field | Default | Meaning |
|---|---|---|
| `sticks.roll` | axis 0 | −1..1 |
| `sticks.pitch` | axis 1, inverted | −1..1 |
| `sticks.throttle` | axis 2 | axis −1..1 mapped to throttle 0..1 |
| `sticks.yaw` | axis 3 | −1..1 |
| `mode` | axis 4, threshold 0.5 | high allows autonomous pursuit |
| `breakout` | 0.25 | stick deflection at or above this forces manual |
| `deadzone` | 0.03 | sticks inside this read 0; the rest is rescaled so full stick is still 1 |
| `expo` | 0.0 | 0 linear .. 1 fully cubic; softer near center for fine aim |
| `standoff` | not set | optional `{"axis": N, "min_m": 5, "max_m": 40}`: a knob or slider for the distance the pursuer holds from the target |
| `assist` | not set | optional `{"axis": N, "threshold": 0.5}`: yaw-assist switch |
| `kill` | not set | optional `{"axis": N}`: kill switch, sent as RC channel 7 by `tango sitl` |
| `launch` | not set | optional `{"button": N}` or `{"axis": N}`: each press asks the pursuer to launch (it still needs the mode switch at GUIDED) |
| `calibration` | written by `tango calibrate` | per-axis `center`, `low`, `high` |

### Takeover rules

The pilot always wins:

- Roll, pitch or yaw at or past `breakout`, or the throttle moved by `breakout` (on the same −1..1 scale, so 12.5% of its travel) from where it sat when autonomy armed, forces manual.
- After a breakout, autonomy stays off until the mode switch goes low and back high. Letting go of the sticks never re-engages it.
- At start-up and after the radio is unplugged, the switch must also be cycled before autonomy is allowed.

The pursuer applies the same rules on its side.

### Yaw assist

With the mode switch high and the `assist` switch on, you fly forward, sideways and climb, and the pursuer keeps yaw on the target. Stick movement is flying here, not a breakout. Push the yaw stick past `breakout` to turn yourself; let go and the assist takes yaw back. Turning assist off with the mode switch still high hands the drone back to you and latches like a breakout. Full autonomy then needs a switch cycle.

### Messages

```
{"v":1,"type":"sticks","src":"tango","t":...,"seq":1234,"connected":true,
 "roll":0.0,"pitch":0.0,"yaw":0.0,"throttle":0.5,
 "autonomous":false,"override":false,"deflection":0.0,"latched":false,"standoff_m":15.0}
```

`seq` counts up by one per message so the pursuer can drop late or duplicate datagrams. `autonomous` is true only while the mode switch is high, no breakout has happened since it was raised, and the radio is connected. `override` is true while a stick (or the throttle move) is at or past `breakout`. `latched` is true while manual is being held until the switch is cycled. `assist` is true while yaw assist is on. `standoff_m` is present only when a standoff axis is mapped. An unplugged radio sends `connected: false` and `autonomous: false`.

The pursuer replies to the sending address with `pursuer_status` at 5 Hz:

```
{"v":1,"type":"pursuer_status","t":...,"mode":"autonomous","reason":"tracking",
 "range_m":14.2,"bearing_deg":3.0,"elevation_deg":-1.0,"standoff_m":15.0,"coasting":false,"yaw_by":null}
```

`tango fly` prints mode changes as they happen and the target's range and bearing once a second. In assist, `yaw_by` says whether the assist or the pilot has yaw.

## Flying the simulator (`tango sitl`)

`tango sitl` reads the Tango 2 over USB and sends its channels into ArduPilot's simulator (SITL) radio input, UDP 5501, 50 times a second. The order is the one the drone's Crossfire receiver gives the flight controller: 1 roll, 2 pitch, 3 throttle, 4 yaw, 5 mode switch, 7 kill switch. PWM runs 1000–2000 us around 1500. Pitch forward lowers channel 2 (ArduPilot's convention). The mode switch is sent as three positions (1000 / 1500 / 2000 = LOITER / ALT_HOLD / GUIDED with the chaser's FC setup). Unplugging the radio stops the stream, like switching the transmitter off.

Start the simulator with `python scripts/sitl/fly.py` in drone-backend (`--chaser` to add the chaser), then run `tango sitl` and fly. Uses the same flight map and calibration as `tango fly`.

## Tests

```sh
pip install -e ".[dev]"
pytest
```

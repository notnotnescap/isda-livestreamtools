# ISDA Live Stream Tools

Web-based control tools for live streaming at ISDA: OBS control, PTZ camera
operation, overlay triggers, and a service-timestamp tracker.

Windows live-stream machine: `192.168.1.40` (user `ISDA Brussels`)

## Features

- **OBS control** — WebSocket connection to OBS Studio: start stream/recording,
  autostart on a timer, live recording/streaming status with stats
- **PTZ camera controller** — gamepad-driven VISCA-over-IP camera control
  (pan/tilt/zoom, presets, exposure, focus) with a live status panel
- **Overlays** — trigger animated lower-third overlays in OBS via a transparent
  browser-source page (SSE)
- **Timestamps** — track service segments (song, sermon, prayer, …) with
  copyable timestamps and localStorage persistence
- **GPU watchdog** *(Linux only)* — polls `nvidia-smi`, warns when the NVIDIA
  GPU is lost (Xid 79)

## Architecture

```
app.py              Flask backend: control UI, overlay SSE, PTZ status API
ptz_controller.py   Standalone process: gamepad → camera commands, writes state
ptz/                PTZ modules (config re-exports, camera, gamepad, state)
run/joystick.bat    Launches PTZ controller in a visible window (Windows)
static/             Frontend (Tailwind CSS, OBS WebSocket JS)
templates/          index.html (control UI) + overlay.html (OBS browser source)
config.py           Loads all settings from config.yaml
```

## Configuration

**All configuration lives in `config.yaml`** (single source of truth):

1. Copy the template:
   ```bash
   cp config.example.yaml config.yaml
   ```
2. Edit `config.yaml` with your values:

   | Section | What it controls |
   |---|---|
   | `obs` | OBS Studio WebSocket IP, port and password |
   | `ptz.cameras` | VISCA-over-IP camera addresses |
   | `ptz.osee_*` | OSEE GoStream Deck host, port, transition packets |
   | `ptz.sensitivity` | Joystick → camera speed curves |
   | `ptz.controls` | Gamepad button/axis/hat mappings (pygame IDs) |
   | `app` | Flask host, port, debug mode |

> ⚠️ `config.yaml` is gitignored and contains real credentials — never commit it.

## Setup

```bash
uv sync          # Python dependencies (Flask, pygame, visca-over-ip, numpy, pyyaml)
npm install      # Node dev dependencies (Tailwind)
npm run build    # Build static/css/output.css from input.css
```

## Run (Windows live-stream machine)

### Flask web app — auto-starts via Task Scheduler

The `ISDA-Flask` scheduled task (runs at user login, background):
```
.venv\Scripts\python.exe app.py
```

Open <http://192.168.1.40:5000/> for the control UI.
Add <http://192.168.1.40:5000/overlay> as an OBS browser source (transparent).

### PTZ controller — double-click `joystick.bat`

Double-click `joystick.bat` on the desktop (or run `run/joystick.bat` from the
repo). A CMD window stays open — close it to stop the controller.

To auto-start at login, place a shortcut to `joystick.bat` in the Windows
Startup folder:
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`

## Control mapping (8BitDo Ultimate 2C)

| Input | Action |
|-------|--------|
| Left stick Y | Zoom |
| Right stick X | Pan |
| Right stick Y | Tilt |
| Left trigger / Right trigger | Digital pan left/right |
| L3 (stick click) | Hold for quick zoom |
| R3 (stick click) | Hold for quick pan |
| B | Recall camera preset 0 (home) |
| LB / RB | OSEE cut / auto transition |
| D-pad up/down | Exposure up/down |
| D-pad left/right | Focus near/far |
| A | Hold to toggle focus tracking |

## Development

- CSS is Tailwind; edit `static/css/input.css`, then `npm run build`
- PTZ state is shared between processes via a JSON file in the OS temp dir

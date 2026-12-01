# 📢 Pi PA core

Turn a Raspberry Pi into a simple **Wi-Fi PA system**: it makes its own Wi-Fi, indexes the music on its SD card,
and anyone on that Wi-Fi can **hold-to-talk from their phone**, browse/queue music and **schedule** what plays.
Talk (PTT) always has priority over music.

## ⚡ One-line install

On a fresh **Raspberry Pi OS Bookworm 64-bit** (Lite or Desktop) with internet (Ethernet or Wi-Fi):

```bash
curl -fsSL https://raw.githubusercontent.com/vibhvesh/pi-pa-core/main/get.sh | sudo bash
```

With your own settings (env vars go **after** `sudo`) and the optional starter music library:

```bash
curl -fsSL https://raw.githubusercontent.com/vibhvesh/pi-pa-core/main/get.sh | \
  sudo PA_SSID="School-PA" PA_WIFI_PASS="secret123" ADMIN_PIN=1234 PA_SEED_LIBRARY=1 bash
```

Then join Wi-Fi **PA-System** (password `pa-system-123` unless you changed it) and open **http://pa.local**
(or http://10.42.0.1). To talk, use **https://10.42.0.1** and accept the certificate warning once.
**Update:** run the same line again; your settings are kept.

> ⚠️ The hotspot takes over `wlan0`. If you installed over Wi-Fi SSH, you are disconnected at the end of the install. Reconnect through the PA hotspot (`ssh pi@10.42.0.1`) or use Ethernet. Use Ethernet for later updates, or plug in a USB Wi-Fi dongle and set `PA_AP_IFACE=wlan1`.

![screens](docs/screenshots.png)

## Features

| | |
|---|---|
| 🔊 **Audio output, switchable live** | USB sound card, **Bluetooth speaker** (scan, pair, connect, remembered, auto-reconnect), 3.5 mm jack (Pi 3/4), HDMI. **Auto** picks USB → Bluetooth (when connected) → jack → HDMI. Change it in the web app (Output tab); the choice is remembered. |
| 🎵 **Media index** | Scans `~/media` on the SD card **plus any USB stick mounted under `/media`** for mp3/wav/ogg/flac/m4a. Tags and duration come from mutagen and are stored in SQLite. Changes are picked up instantly by inotify, by a periodic rescan, or when you tap **Rescan**. `.m3u` playlists (relative paths) are supported. |
| 📶 **Own Wi-Fi** | NetworkManager hotspot on `wlan0`, `10.42.0.1`, `pa.local`. No internet needed. |
| 🎙️ **Hold-to-talk** | From any phone browser, sent as PCM over a secure WebSocket. One talker at a time; others see "X is talking". |
| 📃 **Library / queue** | Search, browse folders and playlists, ▶ play now, ＋ add to queue, multi-select. |
| ⏰ **Schedules** | Pick tracks, a folder or a playlist, a time, and how often it repeats (daily, weekdays, weekends, chosen days, or once on a date). You can also set a volume and shuffle. |
| 🥇 **Priority** | **PTT always wins.** An optional chime plays, then music pauses (or ducks, if `DUCK_MODE=duck`). A schedule that fires while someone talks waits and starts right after them. The interrupted song is re-queued and resumes where it stopped. |

## Architecture

![architecture](docs/architecture.png)

<details><summary>Mermaid source</summary>

```mermaid
flowchart LR
  UI["Phone web app"] -->|Wi-Fi| AP["Hotspot 10.42.0.1"] --> API["FastAPI :80/:443"]
  API --> ARB{"Priority arbiter"} --> ENG["Playback engine"]
  API --> SCH["Scheduler"] --> ENG
  ENG --> MPV["mpv"] --> PW["PipeWire"]
  ARB --> PCAT["pacat voice"] --> PW
  API --> OUT["Output mgr (pactl)"] --> PW
  API --> BT["Bluetooth (bluetoothctl)"]
  SD[/"SD + USB music"/] --> IDX[("SQLite index")] --> ENG
  PW --> USB["USB card"] & BTS["BT speaker"] & JACK["3.5 mm"] & HDMI["HDMI"]
```
</details>

PipeWire does the mixing (music + voice), handles Bluetooth A2DP and switches outputs at runtime with `pactl set-default-sink`. Streams that are already playing move to the new output.

## Hardware

* Raspberry Pi 3B+, 4 or 5 (any RAM size), 16 GB+ SD card, good power supply
* Speaker: powered speaker on a **USB sound card** (best quality/latency), **3.5 mm jack** (Pi 3/4 only), Bluetooth speaker, or HDMI audio
* Optional: USB stick with more music (auto-mounted under `/media` on Desktop; on Lite mount it there yourself)

## Settings (installer env vars)

| Variable | Default | |
|---|---|---|
| `PA_SSID` / `PA_WIFI_PASS` | `PA-System` / `pa-system-123` | Hotspot name/password (≥ 8 chars) |
| `PA_COUNTRY` | `IN` | Wi-Fi country |
| `PA_AP_IFACE` | `wlan0` | Radio for the hotspot |
| `PA_HOSTNAME` | `pa` | → `pa.local` |
| `PA_USER` | the sudo user | Owns the audio session and the music folder |
| `MEDIA_DIR` | `/home/<user>/media` | Music folder on the SD card |
| `ADMIN_PIN` / `PTT_PIN` | empty | Lock output/schedule/transport controls / talking |
| `DEFAULT_OUTPUT` | `auto` | `auto`, `usb`, `bluetooth`, `jack`, `hdmi` |
| `DUCK_MODE` | `pause` | `pause` or `duck` while someone talks |
| `PA_SEED_LIBRARY=1` | off | Download the **pi-Mp3** starter library (≈170 MB of royalty-free music by Kevin MacLeod, CC-BY, plus chimes) from the [release](https://github.com/vibhvesh/pi-pa-core/releases/tag/seed-v1) |
| `FORCE_HOTSPOT=1` | off | Recreate the hotspot on re-run |

The runtime config is `/etc/pi-pa-core/pa.env` (`sudo systemctl restart pi-pa-core` after editing).
Run `pa-status` for a health report and `journalctl -u pi-pa-core -f` for logs. To remove: `sudo /opt/pi-pa-core/uninstall.sh` (add `PURGE=1` to also delete config and data).

## Adding music

Copy files into `~/media` (scp, USB stick, or SD card reader). Sub-folders appear as folders in the app. Or load the starter set:
`sudo /opt/pi-pa-core/scripts/seed-library.sh https://github.com/vibhvesh/pi-pa-core/releases/download/seed-v1/pi-mp3.zip ~pi/media pi`

## Caveats

* **Bluetooth latency.** A2DP adds about 150–300 ms (some speakers more) and can drop out at range. That is fine for music, but talk sounds slightly delayed. Use a USB sound card or the jack for the best PTT.
* **Pi 5 has no 3.5 mm jack.** Use a USB sound card, a Bluetooth speaker or HDMI.
* **HTTPS certificate.** Browsers only allow the microphone on secure pages, so the Pi serves a self-signed certificate. Each phone has to tap "Advanced → Proceed" once on `https://10.42.0.1`. Browsing and queueing work over plain http.
* **Headless Bluetooth.** The installer enables linger for the user and adds a WirePlumber override, so Bluetooth audio works without a desktop login.
* **No internet features yet.** Internet sharing, Sanket PTT bridging and internet radio are planned future add-ons. See the separate pi-pa-system design.

## Development (no Pi needed)

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python -m pytest -q          # tests (mocked audio, pactl, bluetoothctl)
PYTHON=../.venv/bin/python PA_MEDIA_DIRS=~/Music ../scripts/run-dev.sh   # http://localhost:8080, mock audio
python tools/ptt_test_client.py --name Test ws://localhost:8080/ws/ptt   # fake talker
```

Code layout (small modules for easy debugging):

```
backend/pacore/
  config.py db.py runner.py events.py        settings, SQLite, subprocess helper, event bus
  media/   index.py tags.py watcher.py       SD/USB scan → SQLite, inotify + mount polling
  audio/   outputs.py bluetooth.py           pactl sink detect/choose/switch, bluetoothctl pair/connect
           player.py voice.py arbiter.py     mpv music, pacat voice, PTT-priority floor
           fakes.py                          fake pactl/bluetoothctl for tests + laptop demo
  playqueue.py playback.py scheduler.py      queue, engine (queue + schedule layers), timed blocks
  ptt.py container.py app.py server.py       PTT session, wiring, FastAPI, HTTP+HTTPS
  api/     library playback schedule outputs system ws
web/       index.html css/ js/{app,api,talk,library,queue,schedule,output,selection,ptt,pcm-worklet}.js
install.sh get.sh uninstall.sh  systemd/  network/  config/  scripts/  tools/
```

## License

MIT for the code. The starter music in the release asset has its own credits (CC-BY 4.0; see CREDITS.md inside the zip).

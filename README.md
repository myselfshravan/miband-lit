# miband-lit ⌚️❤️

[![CI](https://github.com/myselfshravan/miband-lit/actions/workflows/ci.yml/badge.svg)](https://github.com/myselfshravan/miband-lit/actions/workflows/ci.yml)

**I cracked my Mi Band 5's Bluetooth auth handshake and now my heartbeat streams
live into my own code.** No Zepp app. No cloud. A ₹2000 fitness band, a Mac,
and Python.

- 📈 **Live heart-rate dashboard**: a real-time chart plus a hacker-style
  terminal feed, one colour-coded line per reading.
- 📳 **Talk back to the band**: push text notifications and vibrations to your
  wrist from any script, webhook or cron job.
- 💡 **Your pulse drives the room**: a WiZ smart bulb glides from green to red
  as your heart rate climbs.

> 📖 **The full story:** [`BLOG.md`](BLOG.md): how I cracked the AES auth
> handshake, fought a sensor that refused to turn on, and survived the
> Bluetooth gremlins.

**Stack:** Python · [`bleak`](https://github.com/hbldh/bleak) (BLE) · Streamlit ·
SQLite · macOS. Tested on a Mi Band 5; the protocol is shared with Mi Band 4.

## How it works

```
 Mi Band 5 ──BLE──▶ band_service.py ──▶ miband.db (SQLite, WAL)
   ▲   AES-128 challenge/response          │        ▲
   │   + HR keep-alive                     │        │ commands
   │                                       ▼        │
   └──── notify / vibrate ◀──── commands ◀─┤    dashboard.py (Streamlit)
                                           ├──▶ console.py   (terminal feed)
                                           └──▶ wiz_pulse.py ──UDP:38899──▶ WiZ bulb
```

1. **Auth.** The band refuses sensor data until you prove you hold its 16-byte
   key. It sends a random challenge; `band_service.py` encrypts it with
   AES-128-ECB and sends it back. `Auth: SUCCESS`.
2. **Stream.** It fires the optical sensor, keeps the session alive with a
   ping every ~10 s, and writes every BPM into SQLite.
3. **Fan out.** Everything else (dashboard, terminal feed, smart bulb, your
   own scripts) reads that database. Only one process ever touches Bluetooth.

## Quickstart

```sh
git clone https://github.com/myselfshravan/miband-lit.git
cd miband-lit
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt

# Auth-key extractor (used once, see below)
git clone https://github.com/argrento/huami-token.git

# Your secrets go here (gitignored)
cp config.example.sh config.sh   # then fill in BAND_UUID + AUTH_KEY
```

Then turn your phone's Bluetooth off (the band talks to one device at a time),
strap the band on, and launch:

```sh
./start_dashboard.sh
```

Everything runs in the local `venv/`. Run scripts with `./venv/bin/python ...`.

### One-time: get your band's auth key

The band's 16-byte key was created when Zepp first paired it. `huami-token`
pulls it from your own Zepp account:

```sh
# You log in to YOUR Zepp account; it talks to Zepp's servers, not me.
./venv/bin/python huami-token/main.py --method amazfit -e you@example.com -b
```

It prompts for your Zepp password, then prints each paired device:

```
Device 0:
  MAC: C8:0F:xx:xx:xx:xx, Active: Yes
  Key: 0x3f9a7c1e...   <-- this 32-hex-char value is your auth key
```

Copy the key (the part after `0x`) into `AUTH_KEY` in `config.sh`. It only
changes if you re-pair the band, so you do this once.

### One-time: find your band's UUID

```sh
./venv/bin/python scan.py
```

macOS shows a per-Mac CoreBluetooth UUID, not the band's MAC. Put it in
`BAND_UUID` in `config.sh`.

## The demo

`./start_dashboard.sh` cycles the Mac's Bluetooth to free the band, then starts
the **band service** (BLE), the **WiZ bulb sync** and **Streamlit** in the
background. The **hacker-style console feed** (`console.py`) takes the
foreground terminal: a colour-coded line per reading, trend arrows, and the live
bulb colour. The dashboard is at http://localhost:8501. Ctrl-C stops everything.

Hold your breath, watch the BPM dip in the terminal feed, then point at the
dashboard chart, the band and the light, all moving together.

The dashboard gives you:
- A live BPM chart (adjustable window), current/min/max/average, and connection status.
- **Send notification**: the text shows on the band's screen. The "type" picks
  the ANS category (sms/call/email/…), which changes the icon. Up to 80 bytes
  of text in a single BLE write; longer text is trimmed cleanly, emoji included.
- **Vibrate band**: buzzes it (handy as a "find my band" ping).

The band service logs to `band_service.log` and reconnects automatically if the
link drops.

## ⚡ Heart rate → WiZ bulb colour

Got a WiZ smart bulb on the same Wi-Fi? Your heart rate drives its colour in
real time: **green** at rest → yellow → **red** when it climbs. The bulb sync
starts with `./start_dashboard.sh` (set `WIZ_BULB=0` to skip it), or run it on
its own next to the band service:

```sh
./venv/bin/python wiz_pulse.py            # auto-discovers bulb + auto-scales range
WIZ_IP=192.168.1.4 ./venv/bin/python wiz_pulse.py
HR_LOW=80 HR_HIGH=115 ./venv/bin/python wiz_pulse.py   # fixed range overrides auto
```

The colour range **auto-scales** to your last 3 minutes of heart rate, so the
full green→red sweep always maps onto your actual fluctuation. A fixed 50–150
range would squash a resting 83–109 into one yellow-green: the bulb would look
stuck. Set `HR_LOW`/`HR_HIGH` to pin a fixed range.

The bulb eases toward each new reading at ~12 fps (`WIZ_FPS` / `WIZ_EASE`), so
the light *glides* between readings instead of snapping. Colour commands go
out as JSON over UDP port 38899. The `WizLight` class comes from my
[wiz-hack](https://github.com/myselfshravan/wiz-hack) project.

## 🔌 Hook anything into the band

The SQLite store is an integration point in both directions:

```python
import store
# Outbound: buzz your wrist from any script / webhook / cron
store.add_command("notify", {"text": "Deploy finished ✅", "category": "sms"})
# Inbound: react to live heart rate
ts, bpm = store.latest_reading()
```

AI-token-usage alerts, CI results, anything with an API can land on your wrist,
and anything can react to your heart rate.

## Under the hood

- **Why two processes.** `band_service.py` holds the single BLE connection,
  streams HR into `miband.db`, and drains a commands table. `dashboard.py`
  only reads the DB and writes commands. Streamlit reruns top-to-bottom on
  every click and can't hold a live connection, and the band only allows one
  connection anyway. A lock file stops a second band service from fighting
  the first.
- **The sensor needs coaxing.** On this firmware the "continuous" command is
  accepted but often leaves the LEDs dark. The *manual* one-shot command
  (`0x15 0x02 0x01`) physically fires them. `MODE=manual` re-triggers it on a
  timer; `MODE=continuous` (the dashboard default) streams values about every
  3 s once it gets going.
- **Never send STOP mid-session.** The band runs a ~15–20 s measurement
  session, then stops. Re-issuing `START` re-kicks it; `STOP` mid-session
  kills the stream. So the service only ever re-kicks.
- **One reading every few seconds, not per-beat.** The Mi Band 5 reports an
  *averaged BPM* over BLE, with no RR-interval (beat-to-beat) data. The bulb
  smoothing makes that coarse stream look continuous.

## Tests

```sh
./venv/bin/python -m unittest discover tests
```

Hardware-free checks for the colour mapping, auto-range, SQLite store, key
parsing and notification encoding. They run without a band or a Bluetooth stack.

## Manual invocation (without the launcher)

```sh
./venv/bin/python scan.py                          # find the band's UUID
./venv/bin/python heartrate.py <UUID> <AUTH_KEY>   # prints HR; MODE=manual by default
DURATION=60 ./venv/bin/python heartrate.py <UUID> <AUTH_KEY>   # stop after ~60 s
./venv/bin/python band_service.py <UUID> <AUTH_KEY>            # service only, no UI
```

## Troubleshooting

- **`Auth: FAILED - wrong key`**: the key is wrong or the band was re-paired.
  Re-run huami-token. Copy the value *after* `0x` and drop the `0x`.
- **`Auth: timed out`**: usually the band is still bonded to the phone, or it
  reconnected to Zepp mid-handshake. Kill Zepp / phone Bluetooth and retry.
- **scan.py shows nothing / "Band not found"**: the band isn't advertising.
  Either the phone is holding it (turn phone Bluetooth off), or the Mac has a
  wedged half-open connection from a previous run. Fix the Mac side with
  `blueutil -p 0 && sleep 3 && blueutil -p 1` (the launcher does this for you).
  Also confirm macOS has Bluetooth permission for your terminal app
  (System Settings → Privacy & Security → Bluetooth).
- **Connect hangs with no output**: almost always the phone re-grabbed the
  band, or a wedged Mac connection. Cycle the Mac's Bluetooth and retry.
- **Connects but no HR values**: make sure the band is actually on your wrist;
  the optical sensor won't fire in open air.

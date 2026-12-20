# scd_30_air_monitoring

<p align="center">
  <img src="docs/social-preview.png" alt="SCD30 Air Monitoring – CO2, temperature and humidity on an OLED display and a web dashboard">
</p>

Simple indoor air quality display: a Raspberry Pi Zero W (32-bit Raspberry Pi OS)
reads CO2, temperature and relative humidity from a **Sensirion SCD30** and
shows them on an **SH1106 OLED** (128x64, I2C). Optionally the readings are
stored in an **SQLite** database and shown on a **web dashboard** in the local
network.

## Preview

<p align="center">
  <img src="docs/preview.png" alt="OLED display in four states: waiting for data, good, ventilate!, POOR" width="400"><br>
  <em>OLED display (SH1106, 128x64): start-up screen and the three CO2 ratings.</em>
</p>

<p align="center">
  <img src="docs/dashboard.png" alt="Web dashboard (24 h view)"><br>
  <em>Web dashboard (1 h view), see <a href="#database-and-dashboard">Database and dashboard</a>.</em>
</p>

## Wiring

Both devices share I2C bus 1.

| Signal | Pi pin        | SCD30 | SH1106 |
|--------|---------------|-------|--------|
| 3.3 V  | Pin 1         | VIN   | VCC    |
| GND    | Pin 9         | GND   | GND    |
| SDA    | Pin 3 (GPIO2) | SDA   | SDA    |
| SCL    | Pin 5 (GPIO3) | SCL   | SCL    |

I2C addresses: SCD30 `0x61`, SH1106 `0x3C` (some modules: `0x3D`).

<p align="center">
  <img src="docs/wiring.svg" alt="Wiring plan">
</p>

The diagram is generated from [`docs/wiring.yml`](docs/wiring.yml) with
[WireViz](https://github.com/wireviz/WireViz) (`pip install wireviz`, needs
Graphviz). After changing the YAML, re-render it:

```bash
wireviz -f s docs/wiring.yml
```

Notes:

- The Pi has 1.8 kΩ pull-up resistors on SDA/SCL, so no external pull-ups
  are needed.
- Use 3.3 V, not 5 V: the Pi's I2C pins are not 5 V tolerant, and some OLED
  modules pull SDA/SCL up to their supply voltage.
- Keep the I2C wires short: long lines make the SCD30's clock stretching
  even less reliable.

## Setup on the Pi

1. Enable I2C: `sudo raspi-config` → *Interface Options* → *I2C*.

2. **Lower the I2C clock** – the SCD30 uses clock stretching, which the
   Raspberry Pi does not handle reliably at 100 kHz. Add to
   `/boot/firmware/config.txt` (older systems: `/boot/config.txt`):

   ```
   dtparam=i2c_arm=on
   dtparam=i2c_arm_baudrate=10000
   ```

   Reboot, then check that both devices are detected:

   ```bash
   sudo apt install -y i2c-tools
   i2cdetect -y 1      # should show 3c and 61
   ```

3. Packages and Python environment:

   ```bash
   sudo apt install -y git python3-venv python3-dev libopenjp2-7 libjpeg-dev fonts-dejavu-core
   git clone git@github.com:51moon/scd_30_air_monitoring.git ~/scd_30_air_monitoring
   cd ~/scd_30_air_monitoring
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

   On 32-bit Raspberry Pi OS, wheels (e.g. Pillow) are fetched from
   piwheels.org automatically.

4. Test run:

   ```bash
   python air_monitor.py -v
   ```

   The user must be in the `i2c` group (`sudo usermod -aG i2c $USER`, then log in again).

## Configuration

All settings live in one file, [`config.toml`](config.toml), which both
`air_monitor.py` and `dashboard.py` read at start:

| Setting                  | Meaning                                              | In `config.toml` |
|--------------------------|------------------------------------------------------|------------------|
| `general.timezone`       | Time zone for the local time (CSV export, `ts_local`) | `Europe/Berlin`  |
| `sensor.i2c_port`        | I2C bus                                              | `1`              |
| `sensor.interval`        | SCD30 measurement interval in s (2–1800)             | `2`              |
| `sensor.altitude`        | Altitude above sea level in m (CO2 compensation)     | not set          |
| `sensor.temp_offset`     | Temperature offset in °C (self-heating)              | `2.2`            |
| `sensor.asc`             | Automatic self-calibration `"on"`/`"off"`            | `"off"`          |
| `display.oled_address`   | SH1106 address                                       | `0x3C`           |
| `display.rotate`         | Rotate display (0–3, 90° steps)                      | `0`              |
| `calibration.frc_wait`   | Seconds to measure before `--frc` is applied         | `300`            |
| `storage.db`             | SQLite database (written by the monitor, read by the dashboard) | `data/air.db` |
| `storage.log_interval`   | Aggregation interval for the database in s           | `60`             |
| `dashboard.host`         | Listen address of the dashboard                      | `0.0.0.0`        |
| `dashboard.port`         | Listen port of the dashboard                         | `8080`           |

A setting that is commented out keeps its default; for `altitude`,
`temp_offset` and `asc` that means the value already stored in the sensor
stays unchanged. Relative paths are relative to the repo directory.
Unknown or invalid settings stop the program with an error message.

**Your own settings:** to keep `git pull` from conflicting with your changes,
put them in `config.local.toml` next to `config.toml` (listed in
`.gitignore`). It only needs the values you change and is read after
`config.toml`, for example:

```toml
[sensor]
altitude = 250
temp_offset = 1.8
```

**Command-line options** override the file for a single run; `--help` shows
the values currently in effect. `--config FILE` reads another file (and
`FILE.local.toml` next to it).

| Option            | Overrides               |
|-------------------|-------------------------|
| `--port`          | `sensor.i2c_port`       |
| `--oled-address`  | `display.oled_address`  |
| `--rotate`        | `display.rotate`        |
| `--interval`      | `sensor.interval`       |
| `--altitude`      | `sensor.altitude`       |
| `--temp-offset`   | `sensor.temp_offset`    |
| `--asc`           | `sensor.asc`            |
| `--frc PPM`       | Forced recalibration to this CO2 value (ppm), then exit |
| `--frc-wait`      | `calibration.frc_wait`  |
| `--db` / `--no-db`| `storage.db`            |
| `--log-interval`  | `storage.log_interval`  |
| `--tz`            | `general.timezone`      |
| `-v`              | Log measurements (off by default) |

`dashboard.py` accepts `--db`, `--host`, `--port` and `--tz`
(overrides `general.timezone`).

`altitude`, `temp_offset` and `asc` are stored in the sensor itself and are
written again at every start of `air_monitor.py`. A new `temp_offset`
replaces the old one; it is not added to it.

### Determining the temperature offset

The SCD30 warms itself (and is warmed by the Pi), so it reads too high.
Note a few readings of a reference thermometer next to the sensor, at
different temperatures, and compare them with the stored values at the same
minutes: `temp_offset` = current offset + mean of (sensor − reference). With
the offset set, the sensor also corrects its humidity reading. Values already
in the database are not changed.

## Calibration

The SCD30 is factory-calibrated, but its CO2 reading drifts over time (and
after transport or soldering). There are two ways to correct it:

**Forced recalibration (FRC)** – recommended once after setup. Set
`sensor.altitude` first, as it affects the CO2 reading. Stop the service so only
one process talks to the sensor, take the Pi outside (fresh air is about
430 ppm) and run:

```bash
sudo systemctl stop air-monitor
python air_monitor.py --frc 430 -v     # measures 5 min, then calibrates and exits
sudo systemctl start air-monitor
```

Don't breathe on the sensor while it measures. The display shows the
remaining time; Ctrl+C aborts without changing anything. Instead of outdoor
air you can also use the reading of a calibrated reference device (400–2000 ppm).

**Automatic self-calibration (ASC)** – the sensor treats the lowest reading of
the past days as 400 ppm. This only works if it runs continuously and gets
fresh air for at least 1 hour every day; the first correction happens after
about 7 days. Don't use it in rooms that are never properly aired.

Switch it with `asc = "on"` or `asc = "off"` in the `[sensor]` section of the
configuration and restart the service. The current ASC state is logged at
every start.

## Autostart (systemd)

`air-monitor.service` assumes the user `pi` and the repo in
`/home/pi/scd_30_air_monitoring`. If that matches your setup:

```bash
sudo cp air-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now air-monitor
journalctl -u air-monitor -f
```

**Different user or path:** create a local copy, which is ignored by git
(`*.local.service` is listed in `.gitignore`), so `git pull` never overwrites it:

```bash
cp air-monitor.service air-monitor.local.service
```

Edit `air-monitor.local.service` and adapt `User=`, `WorkingDirectory=` and
`ExecStart=` to your user and repo path (all other settings are in
[`config.toml`](#configuration)), then install it:

```bash
sudo cp air-monitor.local.service /etc/systemd/system/air-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now air-monitor
journalctl -u air-monitor -f
```

## Database and dashboard

```mermaid
flowchart TB
    subgraph pi["Raspberry Pi Zero"]
        subgraph mon["air-monitor.service"]
            scd30["SCD30<br/>CO2 · T · RH<br/>every 2 s"] --> oled["SH1106 OLED"]
            scd30 --> agg["1-minute aggregation<br/>median · min · max"]
        end
        agg -->|"write, once a minute"| db[("SQLite (WAL)<br/>data/air.db")]
        subgraph dash["air-dashboard.service"]
            web["Flask / waitress :8080<br/>GET / → index.html + SVG charts<br/>GET /api/latest<br/>GET /api/data?range=24h<br/>GET /api/export.csv"]
        end
        db -->|"read-only"| web
    end
    browser["Browser in the LAN<br/>(phone / PC)"] -->|HTTP| web
```

With `storage.db = "data/air.db"` (set in `config.toml`), `air_monitor.py`
collects the readings over `storage.log_interval` seconds (default 60) and writes
one row per interval with median, minimum and maximum of CO2, temperature and
humidity. That is about 50 MB per year, written once a minute to spare the
SD card.

The Pi Zero has no real-time clock: readings are only stored once the system
clock has been set via NTP (a warning is logged until then).

`dashboard.py` serves a web page with the current values and charts
(median as line, min–max as shaded band; 1 h to 1 year, CSV export) on
port 8080. For longer ranges the data is combined into coarser steps
(median of the medians, lowest minimum, highest maximum). Gaps without
measurements are bridged by a dashed grey line (linear interpolation
between the last median before and the first median after the gap); the
tooltip there says "no measurement" and shows the interpolated value.
This is only drawn in the browser: the API and the CSV export contain
measured values only. It opens the database read-only
and runs as its own service, so the display keeps working if it fails.
No internet connection is needed; the charts are plain SVG without
external libraries. A screenshot is shown under [Preview](#preview).

Test run (after `pip install -r requirements.txt`):

```bash
python dashboard.py
```

Then open `http://<pi-hostname>:8080` in a browser in the same network.
The dashboard has no login: only use it in a trusted home network.

### Autostart of the dashboard (systemd)

The dashboard runs as a second service, `air-dashboard.service`, next to
`air-monitor.service`. Like that one, it assumes the user `pi` and the repo
in `/home/pi/scd_30_air_monitoring`. If that matches your setup:

```bash
sudo cp air-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now air-dashboard
journalctl -u air-dashboard -f
```

**Different user or path:** create a local copy (ignored by git, see
[Autostart](#autostart-systemd)):

```bash
cp air-dashboard.service air-dashboard.local.service
```

Edit `air-dashboard.local.service` and adapt `User=`, `WorkingDirectory=`
and `ExecStart=`, then install it under the regular name:

```bash
sudo cp air-dashboard.local.service /etc/systemd/system/air-dashboard.service
sudo systemctl daemon-reload
sudo systemctl enable --now air-dashboard
journalctl -u air-dashboard -f
```

**Both services use the same database file**, `storage.db` from
`config.toml`: `air-monitor.service` writes it and `air-dashboard.service`
reads it. Don't pass `--db` in only one of the `ExecStart=` lines.

### API endpoints

| Endpoint                         | Content                                     |
|----------------------------------|---------------------------------------------|
| `/api/latest`                    | latest stored row                           |
| `/api/data?range=24h`            | time series (`1h`, `2h`, `6h`, `12h`, `24h`, `2d`, `7d`, `30d`, `1y`) |
| `/api/export.csv?range=30d`      | stored rows of the range as CSV             |

The database stores all timestamps in UTC (`2026-12-04T08:42:00Z`), so they
stay unambiguous across the summer/winter time change. For reading the
database directly, a second column `ts_local` holds the same instant as local
time with UTC offset (`2026-12-04T09:42:00+01:00`), in the time zone of
`air_monitor.py` (`general.timezone` or `--tz`); existing databases get the
column, filled for all old rows, on the next start. The browser shows
local time. The CSV export has two time columns: `time_local` (e.g.
`2026-12-04T09:42:00+01:00`) and `time_utc`. The local time uses the Pi's
system time zone (set it with `sudo raspi-config` → *Localisation Options* →
*Timezone*), or the zone in `general.timezone` (`config.toml`, set to
`Europe/Berlin`) or `--tz`.

## CO2 rating

Based on the [guidance of the German Environment Agency (UBA)](https://www.umweltbundesamt.de/system/files/medien/pdfs/kohlendioxid_2008.pdf):

| CO2 (ppm)   | Display      |
|-------------|--------------|
| < 1000      | `good`       |
| 1000–2000   | `ventilate!` |
| > 2000      | `POOR`       |

## License

[MIT](LICENSE)

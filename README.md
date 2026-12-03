# scd_30_air_monitoring

Simple indoor air quality display: a Raspberry Pi (32-bit Raspberry Pi OS)
reads CO2, temperature and relative humidity from a **Sensirion SCD30** and
shows them on an **SH1106 OLED** (128x64, I2C).

![Display preview](docs/preview.png)

## Wiring

Both devices share I2C bus 1.

| Signal | Pi pin        | SCD30 | SH1106 |
|--------|---------------|-------|--------|
| 3.3 V  | Pin 1         | VIN   | VCC    |
| GND    | Pin 6         | GND   | GND    |
| SDA    | Pin 3 (GPIO2) | SDA   | SDA    |
| SCL    | Pin 5 (GPIO3) | SCL   | SCL    |

I2C addresses: SCD30 `0x61`, SH1106 `0x3C` (some modules: `0x3D`).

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

## Options

| Option            | Meaning                                           | Default |
|-------------------|---------------------------------------------------|---------|
| `--port`          | I2C bus                                           | `1`     |
| `--oled-address`  | SH1106 address                                    | `0x3C`  |
| `--rotate`        | Rotate display (0–3, 90° steps)                   | `0`     |
| `--interval`      | SCD30 measurement interval in s                   | `2`     |
| `--altitude`      | Altitude above sea level in m (CO2 compensation)  | –       |
| `--temp-offset`   | Temperature offset in °C (self-heating)           | –       |
| `-v`              | Log measurements                                  | off     |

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
`ExecStart=` to your user and repo path, then install it:

```bash
sudo cp air-monitor.local.service /etc/systemd/system/air-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now air-monitor
journalctl -u air-monitor -f
```

## CO2 rating

Based on the guidance of the German Environment Agency (UBA):

| CO2 (ppm)   | Display      |
|-------------|--------------|
| < 1000      | `good`       |
| 1000–2000   | `ventilate!` |
| > 2000      | `POOR`       |

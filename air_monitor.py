#!/usr/bin/env python3
"""Read CO2, temperature and relative humidity from a Sensirion SCD30 and
show them on an SH1106 OLED (128x64, I2C).

Hardware: Raspberry Pi (32-bit OS), both devices on I2C bus 1
  SCD30  -> address 0x61
  SH1106 -> address 0x3C

With --db the readings are also aggregated (median, min, max) per --log-interval and stored in
an SQLite database (see dashboard.py).
"""

import argparse
import logging
import signal
import sqlite3
import sys
import time
from pathlib import Path

from luma.core.interface.serial import i2c
from luma.core.render import canvas
from luma.oled.device import sh1106
from PIL import ImageFont
from scd30_i2c import SCD30

import storage

log = logging.getLogger("air_monitor")

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")

# SCD30 commands not wrapped by scd30-i2c (Sensirion interface description)
CMD_ALTITUDE_COMP = 0x5102
CMD_FORCED_RECAL = 0x5204


def load_font(name: str, size: int):
    """Load a DejaVu font, fall back to PIL's built-in font."""
    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        log.warning("Font %s not found, using default font", name)
        return ImageFont.load_default()


def co2_rating(ppm: float) -> str:
    """Rough indoor air rating based on CO2 concentration."""
    if ppm < 1000:
        return "good"
    if ppm < 2000:
        return "ventilate!"
    return "POOR"


def set_altitude_comp(scd30, altitude: int):
    """Set the altitude compensation (m above sea level, stored in the sensor)."""
    scd30._send_command(CMD_ALTITUDE_COMP, num_response_words=0, arguments=[altitude])


def force_recalibration(scd30, ppm: int):
    """Forced recalibration (FRC): tell the sensor the current CO2 level.

    The sensor must have been measuring for at least 2 minutes in a stable
    environment. The correction is stored in the sensor.
    """
    scd30._send_command(CMD_FORCED_RECAL, num_response_words=0, arguments=[ppm])


def get_recalibration_value(scd30):
    """Read back the FRC reference value, or None on error."""
    r = scd30._send_command(CMD_FORCED_RECAL)
    return r[0] if r else None


def co2_reference(value: str) -> int:
    ppm = int(value)
    if not 400 <= ppm <= 2000:
        raise argparse.ArgumentTypeError("must be between 400 and 2000 ppm")
    return ppm


def draw(device, fonts, data, status=None):
    big, small = fonts
    with canvas(device) as d:
        if data is None:
            d.text((0, 0), "SCD30", font=small, fill="white")
            d.text((0, 24), "waiting for data...", font=small, fill="white")
            return

        co2, temp, rh = data
        # Line 1: large CO2 value
        d.text((0, 0), f"{co2:4.0f}", font=big, fill="white")
        d.text((device.width - 30, 4), "ppm", font=small, fill="white")
        d.text((device.width - 30, 18), "CO2", font=small, fill="white")
        # Rating
        d.text((0, 32), status or co2_rating(co2), font=small, fill="white")
        # Separator
        d.line((0, 47, device.width, 47), fill="white")
        # Line 2: temperature and humidity
        d.text((0, 50), f"{temp:4.1f}°C", font=small, fill="white")
        d.text((70, 50), f"{rh:4.1f}%rH", font=small, fill="white")


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=1, help="I2C bus (default: 1)")
    p.add_argument("--oled-address", type=lambda x: int(x, 0), default=0x3C,
                   help="I2C address of the SH1106 (default: 0x3C)")
    p.add_argument("--rotate", type=int, choices=range(4), default=0,
                   help="rotate display: 0..3 (x 90°)")
    p.add_argument("--interval", type=int, default=2,
                   help="SCD30 measurement interval in seconds (2..1800, default: 2)")
    p.add_argument("--altitude", type=int, default=None,
                   help="altitude above sea level in m for CO2 compensation (optional)")
    p.add_argument("--temp-offset", type=float, default=None,
                   help="temperature offset in °C (self-heating, optional)")
    p.add_argument("--asc", choices=("on", "off"), default=None,
                   help="switch automatic self-calibration on/off (stored in the sensor)")
    p.add_argument("--frc", type=co2_reference, default=None, metavar="PPM",
                   help="forced recalibration to PPM (400..2000, outdoor air ~430), "
                        "then exit")
    p.add_argument("--frc-wait", type=int, default=300, metavar="S",
                   help="seconds to measure before applying --frc (min. 120, default: 300)")
    p.add_argument("--db", type=Path, default=None,
                   help="SQLite database for storing measurements (optional)")
    p.add_argument("--log-interval", type=int, default=60,
                   help="aggregation interval for the database in seconds (default: 60)")
    p.add_argument("-v", "--verbose", action="store_true", help="log measurements")
    args = p.parse_args()
    if args.frc is not None and args.frc_wait < 120:
        p.error("--frc-wait must be at least 120 s")
    return args


def run_calibration(scd30, device, fonts, ppm: int, wait: int):
    """Measure for `wait` seconds, then apply a forced recalibration to `ppm`."""
    log.info("Calibration: measuring %d s, then setting %d ppm. "
             "Keep the sensor in the reference air and don't breathe on it.", wait, ppm)
    end = time.monotonic() + wait
    last = None
    while (left := end - time.monotonic()) > 0:
        try:
            if scd30.get_data_ready():
                m = scd30.read_measurement()
                if m is not None:
                    last = m
                    log.info("CO2 %.0f ppm, %d s left", m[0], left)
        except OSError as e:
            log.warning("I2C error: %s", e)
        draw(device, fonts, last, status=f"cal. {left:.0f}s")
        time.sleep(1)

    if last is not None:
        log.info("Last reading before calibration: %.0f ppm", last[0])
    force_recalibration(scd30, ppm)
    log.info("Forced recalibration to %d ppm applied (sensor reports %s)",
             ppm, get_recalibration_value(scd30))


def main():
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    device = sh1106(i2c(port=args.port, address=args.oled_address), rotate=args.rotate)
    fonts = (load_font("DejaVuSans-Bold.ttf", 30), load_font("DejaVuSans.ttf", 12))
    draw(device, fonts, None)

    scd30 = SCD30()
    scd30.set_measurement_interval(args.interval)
    if args.altitude is not None:
        set_altitude_comp(scd30, args.altitude)
    if args.temp_offset is not None:
        scd30.set_temperature_offset(args.temp_offset)
    if args.asc is not None:
        scd30.set_auto_self_calibration(args.asc == "on")
    log.info("Automatic self-calibration: %s",
             {1: "on", 0: "off"}.get(scd30.get_auto_self_calibration_active(), "unknown"))
    scd30.start_periodic_measurement()
    log.info("SCD30 started, interval %d s", args.interval)

    if args.frc is not None:
        try:
            run_calibration(scd30, device, fonts, args.frc, args.frc_wait)
        except KeyboardInterrupt:
            log.info("Calibration aborted, nothing changed")
        device.cleanup()
        return

    aggregator = None
    if args.db is not None:
        aggregator = storage.Aggregator(storage.open_writer(args.db), args.log_interval)
        log.info("Storing %d s medians in %s", args.log_interval, args.db)
        if not storage.clock_is_valid():
            log.warning("System clock not set yet (no NTP?), not storing until it is")

    def shutdown(*_):
        log.info("Shutting down...")
        if aggregator is not None:
            try:
                aggregator.flush()
            except sqlite3.Error as e:
                log.warning("Database error: %s", e)
        device.cleanup()  # turn display off
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    while True:
        try:
            if scd30.get_data_ready():
                m = scd30.read_measurement()
                if m is not None:
                    log.debug("CO2 %.0f ppm, T %.1f °C, RH %.1f %%", *m)
                    draw(device, fonts, m)
                    if aggregator is not None:
                        aggregator.add(*m)
        except OSError as e:  # I2C errors (e.g. clock stretching) are not fatal
            log.warning("I2C error: %s", e)
        except sqlite3.Error as e:  # keep the display running if the DB fails
            log.warning("Database error: %s", e)
        time.sleep(0.5)


if __name__ == "__main__":
    main()

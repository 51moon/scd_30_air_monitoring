"""SQLite storage for SCD30 measurements.

One row per interval (default: 1 minute) holding the mean of all sensor
readings in that interval plus their minimum and maximum.
"""

import sqlite3
import time
from pathlib import Path

# measured quantities; each is stored as <name> (mean), <name>_min, <name>_max
QUANTITIES = ("co2", "temp", "rh")
COLUMNS = tuple(f"{q}{s}" for q in QUANTITIES for s in ("", "_min", "_max"))

# Readings stamped before this date are rejected: the Pi has no RTC, so
# until NTP has synced the clock may still be at 1970 or the last shutdown.
MIN_VALID_TIME = 1704067200  # 2024-01-01 00:00 UTC

SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    ts       INTEGER PRIMARY KEY,  -- Unix time (UTC), start of the interval
    co2      REAL NOT NULL,        -- CO2 in ppm: mean, minimum, maximum
    co2_min  REAL NOT NULL,
    co2_max  REAL NOT NULL,
    temp     REAL NOT NULL,        -- temperature in °C
    temp_min REAL NOT NULL,
    temp_max REAL NOT NULL,
    rh       REAL NOT NULL,        -- relative humidity in %
    rh_min   REAL NOT NULL,
    rh_max   REAL NOT NULL,
    n        INTEGER NOT NULL      -- number of sensor readings in the interval
);
"""


def open_writer(path) -> sqlite3.Connection:
    """Open (and create if needed) the database for writing."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")    # readers don't block the writer
    con.execute("PRAGMA synchronous=NORMAL")  # fewer fsyncs, spares the SD card
    con.executescript(SCHEMA)
    con.commit()
    return con


def open_reader(path) -> sqlite3.Connection:
    """Open an existing database read-only."""
    con = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def clock_is_valid(now=None) -> bool:
    return (time.time() if now is None else now) >= MIN_VALID_TIME


class Aggregator:
    """Collect sensor readings and write one averaged row per interval."""

    def __init__(self, con: sqlite3.Connection, interval: int = 60):
        self.con = con
        self.interval = interval
        self.bucket = None
        self.samples = []

    def add(self, co2: float, temp: float, rh: float, now=None) -> None:
        now = time.time() if now is None else now
        if not clock_is_valid(now):
            return
        bucket = int(now // self.interval) * self.interval
        if self.bucket is not None and bucket != self.bucket:
            self.flush()
        self.bucket = bucket
        self.samples.append((co2, temp, rh))

    def flush(self) -> None:
        """Write the current interval (if any) to the database."""
        if not self.samples:
            return
        samples, self.samples = self.samples, []  # drop them even if the write fails
        n = len(samples)
        values = []
        for series in zip(*samples):  # co2s, temps, rhs
            values += [sum(series) / n, min(series), max(series)]
        cols = ("ts",) + COLUMNS + ("n",)
        self.con.execute(
            f"INSERT OR REPLACE INTO measurements ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            (self.bucket, *values, n))
        self.con.commit()

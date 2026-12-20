"""SQLite storage for SCD30 measurements.

One row per interval (default: 1 minute) holding the median of all sensor
readings in that interval plus their minimum and maximum. The median is
robust against single outliers (e.g. someone breathing at the sensor).
"""

import calendar
import sqlite3
import statistics
import time
from datetime import datetime
from pathlib import Path

# measured quantities; each is stored as <name> (median), <name>_min, <name>_max
QUANTITIES = ("co2", "temp", "rh")
COLUMNS = tuple(f"{q}{s}" for q in QUANTITIES for s in ("", "_min", "_max"))

# Readings stamped before this date are rejected: the Pi has no RTC, so
# until NTP has synced the clock may still be at 1970 or the last shutdown.
MIN_VALID_TIME = 1704067200  # 2024-01-01 00:00 UTC

# timestamps are stored as ISO 8601 text in UTC, e.g. 2026-12-04T08:42:00Z;
# this fixed-width form sorts (and compares) correctly as plain text.
# ts_local holds the same instant as local time with UTC offset, e.g.
# 2026-12-04T09:42:00+01:00, for reading the database directly; ts stays the key.
TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    ts       TEXT PRIMARY KEY,     -- start of the interval, ISO 8601 UTC
    ts_local TEXT,                 -- the same, ISO 8601 local time with UTC offset
    co2      REAL NOT NULL,        -- CO2 in ppm: median, minimum, maximum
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


def to_iso(t: float) -> str:
    """Unix time -> stored timestamp, e.g. 2026-12-04T08:42:00Z."""
    return time.strftime(TS_FORMAT, time.gmtime(t))


def from_iso(ts: str) -> int:
    """Stored timestamp -> Unix time."""
    return calendar.timegm(time.strptime(ts, TS_FORMAT))


def to_local_iso(t: float, tz=None) -> str:
    """Unix time -> ISO 8601 local time with UTC offset, e.g. 2026-12-04T09:42:00+01:00.

    tz=None uses the system time zone. The offset is looked up per timestamp,
    so summer and winter time are both correct.
    """
    d = datetime.fromtimestamp(t, tz) if tz is not None else datetime.fromtimestamp(t).astimezone()
    return d.isoformat(timespec="seconds")


def _migrate_unix_ts(con: sqlite3.Connection) -> None:
    """Convert a database from Unix-time INTEGER ts to ISO 8601 TEXT ts."""
    cols = {r[1]: r[2] for r in con.execute("PRAGMA table_info(measurements)")}
    if cols.get("ts", "").upper() != "INTEGER":
        return
    names = ", ".join(COLUMNS + ("n",))
    with con:  # one transaction: a crash leaves the old table untouched
        con.execute("BEGIN")
        con.execute("ALTER TABLE measurements RENAME TO measurements_old")
        con.execute(SCHEMA)
        con.execute(
            f"INSERT INTO measurements (ts, {names}) "
            f"SELECT strftime('{TS_FORMAT}', ts, 'unixepoch'), {names} "
            "FROM measurements_old")
        con.execute("DROP TABLE measurements_old")


def _migrate_ts_local(con: sqlite3.Connection, tz=None) -> None:
    """Add the ts_local column if missing and fill it for rows that lack it."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(measurements)")}
    with con:
        if "ts_local" not in cols:
            con.execute("ALTER TABLE measurements ADD COLUMN ts_local TEXT")
        rows = con.execute(
            "SELECT ts FROM measurements WHERE ts_local IS NULL").fetchall()
        con.executemany(
            "UPDATE measurements SET ts_local = ? WHERE ts = ?",
            ((to_local_iso(from_iso(ts), tz), ts) for ts, in rows))


def open_writer(path, tz=None) -> sqlite3.Connection:
    """Open (and create if needed) the database for writing.

    tz: ZoneInfo for the ts_local column, None = system time zone.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")    # readers don't block the writer
    con.execute("PRAGMA synchronous=NORMAL")  # fewer fsyncs, spares the SD card
    _migrate_unix_ts(con)
    con.executescript(SCHEMA)
    _migrate_ts_local(con, tz)
    con.commit()
    return con


class _Median:
    """SQLite aggregate MEDIAN(x); SQLite has no built-in one."""

    def __init__(self):
        self.values = []

    def step(self, value):
        if value is not None:
            self.values.append(value)

    def finalize(self):
        return statistics.median(self.values) if self.values else None


def open_reader(path) -> sqlite3.Connection:
    """Open an existing database read-only (with a MEDIAN aggregate)."""
    con = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.create_aggregate("MEDIAN", 1, _Median)
    return con


def clock_is_valid(now=None) -> bool:
    return (time.time() if now is None else now) >= MIN_VALID_TIME


class Aggregator:
    """Collect sensor readings and write one row per interval (median, min, max)."""

    def __init__(self, con: sqlite3.Connection, interval: int = 60, tz=None):
        """tz: ZoneInfo for the ts_local column, None = system time zone."""
        self.con = con
        self.interval = interval
        self.tz = tz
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
            values += [statistics.median(series), min(series), max(series)]
        cols = ("ts", "ts_local") + COLUMNS + ("n",)
        self.con.execute(
            f"INSERT OR REPLACE INTO measurements ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            (to_iso(self.bucket), to_local_iso(self.bucket, self.tz), *values, n))
        self.con.commit()

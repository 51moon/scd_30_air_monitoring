#!/usr/bin/env python3
"""Web dashboard for the SCD30 measurements stored by air_monitor.py --db.

Serves a single page (static/) plus a small JSON API. The database is opened
read-only, so the dashboard can never interfere with the measurement logging.
"""

import argparse
import csv
import io
import logging
import time
from pathlib import Path

from flask import Flask, Response, abort, g, jsonify, request, send_from_directory

import storage

log = logging.getLogger("dashboard")

STATIC_DIR = Path(__file__).resolve().parent / "static"

# SQL expression: stored ISO 8601 timestamp -> Unix time (works on old SQLite too)
UNIX_TS = "CAST(strftime('%s', ts) AS INTEGER)"

# range name -> (duration in s, aggregation step in s); keeps every
# response at roughly 1500 points or fewer
RANGES = {
    "1h":  (3600, 60),
    "2h":  (2 * 3600, 60),
    "6h":  (6 * 3600, 60),
    "12h": (12 * 3600, 60),
    "24h": (24 * 3600, 60),
    "2d":  (2 * 86400, 120),
    "7d":  (7 * 86400, 600),
    "30d": (30 * 86400, 1800),
    "1y":  (365 * 86400, 21600),
}


def create_app(db_path: Path) -> Flask:
    app = Flask(__name__, static_folder=None)

    def db():
        """One read-only connection per request (cheap with SQLite)."""
        if "db" not in g:
            if not db_path.exists():
                abort(503, f"database {db_path} does not exist yet")
            g.db = storage.open_reader(db_path)
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        con = g.pop("db", None)
        if con is not None:
            con.close()

    def parse_range():
        name = request.args.get("range", "24h")
        if name not in RANGES:
            abort(400, f"unknown range, use one of: {', '.join(RANGES)}")
        return RANGES[name]

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC_DIR, name)

    @app.get("/api/latest")
    def latest():
        # the API keeps returning Unix time, which the browser handles directly
        row = db().execute(
            f"SELECT {UNIX_TS} AS ts, {', '.join(storage.COLUMNS)} FROM measurements "
            "ORDER BY measurements.ts DESC LIMIT 1").fetchone()
        return jsonify(dict(row) if row else None)

    @app.get("/api/data")
    def data():
        duration, step = parse_range()
        since = int(time.time()) - duration
        # coarser steps: mean of the means, min of the minima, max of the maxima
        agg = {"": "AVG", "_min": "MIN", "_max": "MAX"}
        exprs = [f"{agg[c[len(q):]]}({c})" for q in storage.QUANTITIES
                 for c in storage.COLUMNS if c.startswith(q)]
        rows = db().execute(
            f"SELECT ({UNIX_TS} / ?) * ? AS t, {', '.join(exprs)} "
            "FROM measurements WHERE ts >= ? GROUP BY t ORDER BY t",
            (step, step, storage.to_iso(since))).fetchall()
        # column-oriented, rounded: compact JSON for the slow Pi Zero
        cols = list(zip(*rows)) if rows else [()] * (1 + len(storage.COLUMNS))
        result = {"step": step, "since": since, "ts": cols[0]}
        for name, values in zip(storage.COLUMNS, cols[1:]):
            digits = 0 if name.startswith("co2") else 1
            result[name] = [round(v, digits) for v in values]
        return jsonify(result)

    @app.get("/api/export.csv")
    def export_csv():
        duration, _ = parse_range()
        since = int(time.time()) - duration
        rows = db().execute(
            f"SELECT ts, {', '.join(storage.COLUMNS)} FROM measurements "
            "WHERE ts >= ? ORDER BY ts", (storage.to_iso(since),))
        units = {"co2": "ppm", "temp": "c", "rh": "percent"}
        header = ["time_utc"]
        for name in storage.COLUMNS:
            q, _, stat = name.partition("_")
            header.append(f"{q}_{stat + '_' if stat else ''}{units[q]}")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        for ts, *values in rows:
            w.writerow([ts] + [round(v, 2) for v in values])
        return Response(buf.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": "attachment; filename=air_quality.csv"})

    return app


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, default=Path("data/air.db"),
                   help="SQLite database written by air_monitor.py (default: data/air.db)")
    p.add_argument("--host", default="0.0.0.0", help="listen address (default: 0.0.0.0)")
    p.add_argument("--port", type=int, default=8080, help="listen port (default: 8080)")
    return p.parse_args()


def main():
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app = create_app(args.db)

    from waitress import serve
    log.info("Dashboard on http://%s:%d (database %s)", args.host, args.port, args.db)
    serve(app, host=args.host, port=args.port, threads=2)


if __name__ == "__main__":
    main()

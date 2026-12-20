"""Central configuration, shared by air_monitor.py and dashboard.py.

Values are read, in increasing priority, from:
  1. the defaults below
  2. config.toml (next to this file, or the file given with --config)
  3. config.local.toml in the same directory (optional, not in git)
  4. command-line options
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # Raspberry Pi OS Bullseye ships Python 3.9
    import tomli as tomllib

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PATH = BASE_DIR / "config.toml"

# section -> key -> (type, default); a default of None means "not set"
SCHEMA = {
    "general": {
        "timezone": (str, None),
    },
    "sensor": {
        "i2c_port": (int, 1),
        "interval": (int, 2),
        "altitude": (int, None),
        "temp_offset": (float, None),
        "asc": (str, None),
    },
    "display": {
        "oled_address": (int, 0x3C),
        "rotate": (int, 0),
    },
    "calibration": {
        "frc_wait": (int, 300),
    },
    "storage": {
        "db": (Path, None),
        "log_interval": (int, 60),
    },
    "dashboard": {
        "host": (str, "0.0.0.0"),
        "port": (int, 8080),
    },
}


class ConfigError(ValueError):
    pass


def _convert(name: str, typ, value, base: Path):
    # bool is a subclass of int in Python, but `interval = true` is a mistake
    if isinstance(value, bool):
        raise ConfigError(f"{name}: expected {typ.__name__}, got a boolean")
    if typ is float and isinstance(value, int):
        return float(value)
    if typ is Path and isinstance(value, str):
        p = Path(value).expanduser()
        return p if p.is_absolute() else base / p
    if not isinstance(value, typ):
        raise ConfigError(f"{name}: expected {typ.__name__}, got {value!r}")
    return value


def _merge(cfg: dict, path: Path) -> None:
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None
    for section, values in data.items():
        if section not in SCHEMA or not isinstance(values, dict):
            raise ConfigError(f"{path}: unknown section [{section}]")
        for key, value in values.items():
            if key not in SCHEMA[section]:
                raise ConfigError(f"{path}: unknown setting {section}.{key}")
            typ = SCHEMA[section][key][0]
            cfg[section][key] = _convert(f"{path}: {section}.{key}", typ, value,
                                         path.parent)
    _validate(cfg, path)


def _validate(cfg: dict, path: Path) -> None:
    s = cfg["sensor"]
    if not 2 <= s["interval"] <= 1800:
        raise ConfigError(f"{path}: sensor.interval must be 2..1800 s")
    if s["asc"] not in (None, "on", "off"):
        raise ConfigError(f"{path}: sensor.asc must be \"on\" or \"off\"")
    if s["temp_offset"] is not None and s["temp_offset"] < 0:
        raise ConfigError(f"{path}: sensor.temp_offset must be >= 0 "
                          "(the SCD30 can only subtract)")
    if cfg["display"]["rotate"] not in range(4):
        raise ConfigError(f"{path}: display.rotate must be 0..3")
    if cfg["calibration"]["frc_wait"] < 120:
        raise ConfigError(f"{path}: calibration.frc_wait must be at least 120 s")


def load(path: Path | None = None) -> dict:
    """Return the configuration as {section: {key: value}}.

    path=None reads config.toml next to this file; a missing default file is
    fine (defaults only), a missing explicitly given file is an error.
    Raises ConfigError on invalid content.
    """
    cfg = {sec: {k: d for k, (_, d) in keys.items()} for sec, keys in SCHEMA.items()}
    explicit = path is not None
    path = Path(path) if explicit else DEFAULT_PATH
    if path.exists():
        _merge(cfg, path)
    elif explicit:
        raise ConfigError(f"config file {path} not found")
    local = path.with_name(path.stem + ".local" + path.suffix)
    if local.exists():
        _merge(cfg, local)
    return cfg


def _add_argument(parser) -> None:
    parser.add_argument("--config", type=Path, default=None, metavar="FILE",
                        help=f"configuration file (default: {DEFAULT_PATH.name}; "
                             "a FILE.local.toml next to it is read afterwards)")


def load_for(parser, argv=None) -> dict:
    """Add --config to `parser`, read that file and return the configuration.

    Call this before adding the other options, so their defaults (and the
    --help output) can come from the configuration. Exits with a usage error
    if the file is invalid.
    """
    _add_argument(parser)
    pre = argparse.ArgumentParser(add_help=False)
    _add_argument(pre)
    known, _ = pre.parse_known_args(argv)
    try:
        return load(known.config)
    except (ConfigError, OSError) as e:
        parser.error(str(e))

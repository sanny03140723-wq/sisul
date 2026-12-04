"""Settings and the facility list shared by the dashboard server and the collection commands."""
import os
from dataclasses import asdict
from pathlib import Path

from .facilities import list_facilities, resolve_facilities
from .paths import ROOT

SETTINGS = frozenset(("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET",
                      "NCP_API_KEY_ID", "NCP_API_KEY", "NAVER_API_KEY_ID", "NAVER_API_KEY",
                      "OPINION_ARCHIVE_DB", "OPINION_DEMO_DB"))


class InputError(ValueError):
    pass


def load_settings(path=None):
    """Read simple KEY=value assignments without sourcing shell code."""
    path = ROOT / ".env" if path is None else Path(path)
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.removeprefix("export ").partition("=")
            name, value = name.strip(), value.strip()
            if name in SETTINGS and sep:
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                os.environ.setdefault(name, value)


def facility_results(text: str):
    selections = resolve_facilities(text) if text.strip() else list_facilities()
    return [asdict(f) for f in selections]

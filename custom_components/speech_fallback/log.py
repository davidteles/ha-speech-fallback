"""Optional comparison log: what Azure and the fallback engine each produced.

Off by default. When on, it writes what people said (speech-to-text) into a
tab-separated file under the config folder, so keep that file private: don't
commit it, share it or include it in public backups.
"""

from __future__ import annotations

import logging
import os
from pathlib import PurePosixPath

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import LOG_HEADER

_LOGGER = logging.getLogger(__name__)


def valid_log_path(value: str) -> bool:
    """A relative path inside the config folder, ending in .tsv, without '..'."""
    path = PurePosixPath((value or "").strip())
    return bool(path.parts) and not path.is_absolute() and ".." not in path.parts and path.suffix == ".tsv"


def _clean(value) -> str:
    return "" if value is None else str(value).replace("\t", " ").replace("\n", " ").strip()


def _append(path: str, line: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write(LOG_HEADER)
        f.write(line)


async def async_log(hass: HomeAssistant, relative_path: str, kind: str, language: str, used: str,
                    azure_ms, fallback_ms, azure: str | None, fallback: str | None) -> None:
    if not valid_log_path(relative_path):
        return
    now = dt_util.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    fields = [now, kind, language, used, azure_ms, fallback_ms, azure, fallback]
    line = "\t".join(_clean(x) for x in fields) + "\n"
    try:
        await hass.async_add_executor_job(_append, hass.config.path(relative_path.strip()), line)
    except OSError as err:  # the log is optional: never break speech because of it
        _LOGGER.warning("Comparison log not written (%s)", err)

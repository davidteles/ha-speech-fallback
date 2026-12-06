"""Diagnostics: settings and Azure status, never the key."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import SpeechFallbackConfigEntry
from .const import CONF_API_KEY


async def async_get_config_entry_diagnostics(hass: HomeAssistant,
                                             entry: SpeechFallbackConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data
    return {
        "data": async_redact_data(dict(entry.data), {CONF_API_KEY}),
        "options": dict(entry.options),
        "azure": {
            "region": data.azure.region,
            "skipping_now": data.azure.skipping,
            "last_error": data.azure.last_error,
            "voices_loaded": len(data.voices),
        },
    }

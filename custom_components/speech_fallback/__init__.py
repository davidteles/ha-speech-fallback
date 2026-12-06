"""Speech Fallback: Azure Speech first, your local speech engines when Azure fails.

One config entry = one Azure Speech resource (key + region). It adds one
speech-to-text and one text-to-speech entity that speak every language Azure
has. The options (all in the UI) set the fallback engines, the timeouts, the
"skip Azure after a failure" rule and the optional comparison log, plus
optional per-language changes (a voice, other fallback engines).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .azure import AzureError, AzureSpeech
from .const import (
    CONF_API_KEY,
    CONF_AZURE_VOICE,
    CONF_DEFAULT_FALLBACK_STT,
    CONF_DEFAULT_FALLBACK_TTS,
    CONF_FALLBACK_STT,
    CONF_FALLBACK_TTS,
    CONF_LANGUAGES,
    CONF_REGION,
    CONF_SKIP_MINUTES,
    DEFAULTS,
    DOMAIN,
    base_language,
    normalize_language,
    pick_locale,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.STT, Platform.TTS]
STORE_VERSION = 1


@dataclass
class SpeechFallbackData:
    azure: AzureSpeech
    settings: dict[str, Any]
    languages: dict[str, dict[str, Any]]  # optional per-language changes, by locale
    voices: list[dict] = field(default_factory=list)  # Azure's voice list (saved, refreshed at startup)

    @property
    def locales(self) -> list[str]:
        """Every locale that works: Azure's, plus any set up by hand."""
        return sorted({v["Locale"] for v in self.voices} | set(self.languages))

    def voices_for(self, locale: str) -> list[str]:
        want = normalize_language(locale)
        return sorted(v["ShortName"] for v in self.voices if normalize_language(v["Locale"]) == want)

    def resolve(self, requested: str | None) -> tuple[str, dict[str, Any]] | None:
        """(locale, settings) for a request, or None if neither Azure nor the options have the language.

        A language set up in the options wins (also for a bare 'pt' or another
        country of the same language). Any other language uses Azure's locale,
        a default voice for it and the default fallback engines.
        """
        want = normalize_language(requested)
        if not want:
            return None
        own: dict[str, Any] | None = None
        locale = ""
        for code, cfg in self.languages.items():  # set up in the options, same spelling
            if normalize_language(code) == want:
                locale, own = code, cfg
        if own is None and "-" not in want:  # a bare 'pt' prefers a set-up 'pt-PT' over Azure's pick
            for code, cfg in self.languages.items():
                if base_language(code) == want:
                    locale, own = code, cfg
                    break
        if own is None:
            picked = pick_locale(self.locales, want)
            if picked is None:
                return None
            locale, own = picked, self.languages.get(picked, {})
        cfg = {
            CONF_FALLBACK_STT: self.settings[CONF_DEFAULT_FALLBACK_STT],
            CONF_FALLBACK_TTS: self.settings[CONF_DEFAULT_FALLBACK_TTS],
            **{k: v for k, v in own.items() if v},
        }
        if not cfg.get(CONF_AZURE_VOICE):
            voices = self.voices_for(locale)
            # Plain neural voices first: "Multilingual" and HD voices speak with another accent or cost more.
            plain = [v for v in voices if "Multilingual" not in v and ":" not in v]
            cfg[CONF_AZURE_VOICE] = (plain or voices or [""])[0]
        return locale, cfg


type SpeechFallbackConfigEntry = ConfigEntry[SpeechFallbackData]


def settings_of(entry: ConfigEntry) -> dict[str, Any]:
    """General settings: the defaults overlaid with what the user changed."""
    return {**DEFAULTS, **{k: v for k, v in entry.options.items() if k in DEFAULTS}}


async def async_setup_entry(hass: HomeAssistant, entry: SpeechFallbackConfigEntry) -> bool:
    settings = settings_of(entry)
    azure = AzureSpeech(async_get_clientsession(hass), entry.data[CONF_API_KEY], entry.data[CONF_REGION],
                        skip_minutes=settings[CONF_SKIP_MINUTES])
    store: Store[list[dict]] = Store(hass, STORE_VERSION, f"{DOMAIN}.{entry.entry_id}.voices")
    data = SpeechFallbackData(azure, settings, dict(entry.options.get(CONF_LANGUAGES, {})),
                              (await store.async_load()) or [])
    entry.runtime_data = data

    async def refresh_voices() -> None:
        try:
            voices = await azure.voices()
        except AzureError as err:
            _LOGGER.debug("Azure voice list not refreshed (%s); using the saved one", err)
            return
        if voices != data.voices:
            data.voices = voices
            await store.async_save(voices)

    if data.voices:
        entry.async_create_background_task(hass, refresh_voices(), "speech_fallback voices")
    else:
        await refresh_voices()  # first start: the languages come from this list
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def _options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SpeechFallbackConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await Store(hass, STORE_VERSION, f"{DOMAIN}.{entry.entry_id}.voices").async_remove()

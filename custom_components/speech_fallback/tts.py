"""Text-to-speech: an Azure neural voice first, the language's fallback engine when Azure fails."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import logging
import time
from typing import Any

from homeassistant.components import tts
from homeassistant.components.tts.helper import get_engine_instance
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SpeechFallbackConfigEntry
from .azure import AzureAuthError, AzureError, AzureSkipped
from .const import (
    CONF_AZURE_TTS_TIMEOUT,
    CONF_AZURE_VOICE,
    CONF_FALLBACK_TTS,
    CONF_FALLBACK_TTS_LANGUAGE,
    CONF_FALLBACK_TTS_VOICE,
    CONF_LOG_ENABLED,
    CONF_LOG_PATH,
    CONF_PRONUNCIATIONS,
    engine_language,
    language_variants,
)
from .log import async_log
from .pronounce import apply_rules

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: SpeechFallbackConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AzureFirstTTS(entry)])


class AzureFirstTTS(tts.TextToSpeechEntity):
    _attr_has_entity_name = True
    _attr_name = "Azure first, local fallback TTS"
    def __init__(self, entry: SpeechFallbackConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_tts"  # unchanged since 0.1.0

    @property
    def supported_options(self) -> list[str]:
        return [tts.ATTR_VOICE, *(self.default_options or {})]

    @property
    def default_options(self) -> Mapping[str, Any] | None:
        """A fingerprint of the pronunciation lists, or None without any.

        Home Assistant keeps spoken sentences and finds them by text, language and options.
        With the fingerprint among the options, a changed list is heard straight away
        instead of the saved audio. Without a list the saved audio stays valid.
        """
        lists = {locale: cfg[CONF_PRONUNCIATIONS] for locale, cfg in self._entry.runtime_data.languages.items()
                 if cfg.get(CONF_PRONUNCIATIONS)}
        if not lists:
            return None
        return {CONF_PRONUNCIATIONS: hashlib.sha256(json.dumps(lists, sort_keys=True).encode()).hexdigest()[:12]}

    @property
    def supported_languages(self) -> list[str]:
        return language_variants(self._entry.runtime_data.locales)

    @property
    def default_language(self) -> str:
        data = self._entry.runtime_data
        return next(iter(data.languages), None) or ("en-US" if "en-US" in data.locales else
                                                    next(iter(data.locales), "en-US"))

    def async_get_supported_voices(self, language: str) -> list[tts.Voice] | None:
        data = self._entry.runtime_data
        matched = data.resolve(language)
        if matched is None:
            return None
        locale, cfg = matched
        names = data.voices_for(locale)
        if cfg.get(CONF_AZURE_VOICE) and cfg[CONF_AZURE_VOICE] not in names:
            names.insert(0, cfg[CONF_AZURE_VOICE])
        return [tts.Voice(name, name) for name in sorted(names)]

    async def async_get_tts_audio(self, message: str, language: str,
                                  options: dict[str, Any]) -> tts.TtsAudioType:
        data = self._entry.runtime_data
        settings = data.settings
        matched = data.resolve(language)
        if matched is None:
            raise HomeAssistantError(f"Language {language} is not set up in Speech Fallback")
        locale, cfg = matched
        voice = options.get(tts.ATTR_VOICE) or cfg.get(CONF_AZURE_VOICE)

        start = time.monotonic()
        try:
            if not voice:
                raise AzureError("no voice set", outage=False)
            spoken = apply_rules(message, cfg.get(CONF_PRONUNCIATIONS))
            return "mp3", await data.azure.synthesize(spoken, locale, voice, settings[CONF_AZURE_TTS_TIMEOUT])
        except AzureAuthError as err:
            reason = str(err)
            self._entry.async_start_reauth(self.hass)
        except AzureError as err:
            reason = str(err)
        except Exception as err:  # noqa: BLE001 - never leave Assist silent because of Azure
            reason = type(err).__name__
            _LOGGER.exception("Azure text-to-speech failed")
        azure_ms = "" if reason == AzureSkipped().args[0] else int((time.monotonic() - start) * 1000)

        engine = cfg.get(CONF_FALLBACK_TTS)
        if not engine or engine == self.entity_id:
            raise HomeAssistantError(f"Azure text-to-speech failed ({reason}) and {locale} has no fallback")
        _LOGGER.debug("Azure text-to-speech failed (%s); using %s", reason, engine)
        fallback_voice = cfg.get(CONF_FALLBACK_TTS_VOICE)
        fallback_language = cfg.get(CONF_FALLBACK_TTS_LANGUAGE)
        if not fallback_language:  # the engine's own spelling, e.g. 'pt_PT' for Piper
            instance = get_engine_instance(self.hass, engine)
            fallback_language = engine_language(getattr(instance, "supported_languages", None), locale)
        start = time.monotonic()
        media_id = tts.generate_media_source_id(
            self.hass, message, engine=engine, language=fallback_language,
            options={tts.ATTR_VOICE: fallback_voice} if fallback_voice else None)
        ext, audio = await tts.async_get_media_source_audio(self.hass, media_id)
        if settings[CONF_LOG_ENABLED]:
            await async_log(self.hass, settings[CONF_LOG_PATH], "tts", locale, "fallback", azure_ms,
                            int((time.monotonic() - start) * 1000), f"[{reason}]", f"{len(message)} chars")
        return ext, audio

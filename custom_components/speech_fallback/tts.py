"""Text-to-speech: an Azure neural voice first, the language's fallback engine when Azure fails."""

from __future__ import annotations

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
    engine_language,
    language_variants,
)
from .log import async_log

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: SpeechFallbackConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AzureFirstTTS(entry)])


class AzureFirstTTS(tts.TextToSpeechEntity):
    _attr_has_entity_name = True
    _attr_name = "Azure first, local fallback TTS"
    _attr_supported_options = [tts.ATTR_VOICE]

    def __init__(self, entry: SpeechFallbackConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_tts"  # unchanged since 0.1.0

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
            return "mp3", await data.azure.synthesize(message, locale, voice, settings[CONF_AZURE_TTS_TIMEOUT])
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

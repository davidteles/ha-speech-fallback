"""Text-to-speech: an Azure neural voice first, the language's fallback engine when Azure fails.

Or the other way around, when the settings say local first.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import contextlib
import hashlib
import json
import logging
import os
import time
from typing import Any

from homeassistant.components import tts
from homeassistant.components.tts.const import DATA_TTS_MANAGER
from homeassistant.components.tts.helper import get_engine_instance
from homeassistant.core import HassJob, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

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
    CONF_TTS_FIRST,
    FIRST_LOCAL,
    LOCAL_TTS_TIMEOUT,
    SECOND_VOICE_SAVED_SECONDS,
    engine_language,
    language_variants,
)
from .log import async_log
from .pronounce import apply_rules

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: SpeechFallbackConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AzureFirstTTS(entry)])


def _remove_files(paths: list[str]) -> None:
    for path in paths:
        with contextlib.suppress(OSError):
            os.remove(path)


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
        """What else decides how a sentence sounds: the pronunciation lists (a fingerprint) and local first.

        Home Assistant keeps spoken sentences and finds them by text, language and options.
        With these among the options, a change is heard straight away instead of the saved
        audio. With neither of them (None) the saved audio stays valid.
        """
        lists = {locale: cfg[CONF_PRONUNCIATIONS] for locale, cfg in self._entry.runtime_data.languages.items()
                 if cfg.get(CONF_PRONUNCIATIONS)}
        options = {}
        if self._entry.runtime_data.settings[CONF_TTS_FIRST] == FIRST_LOCAL:
            options[CONF_TTS_FIRST] = FIRST_LOCAL
        if lists:
            options[CONF_PRONUNCIATIONS] = hashlib.sha256(json.dumps(lists, sort_keys=True).encode()).hexdigest()[:12]
        return options or None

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

    def _second_voice_spoke(self, message: str) -> None:
        """Don't let Home Assistant keep this audio: after one short outage the sentence would have that voice for good.

        Home Assistant saves what an engine says, by sentence and engine, and it does so after this
        entity has handed the audio over. So wait a moment, then forget it. The next time the first
        choice is asked again.
        """
        start = f"{hashlib.sha1(message.encode()).hexdigest()}_"  # how Home Assistant names saved audio
        end = f"_{self.entity_id}".lower()

        async def forget(_now: Any) -> None:
            manager = self.hass.data.get(DATA_TTS_MANAGER)
            memory, files = getattr(manager, "mem_cache", None), getattr(manager, "file_cache", None)
            if memory is None or files is None:  # another Home Assistant version: speech matters more than this
                return
            for key in [key for key in memory if key.startswith(start) and key.endswith(end)]:
                memory.pop(key, None)
            names = [files.pop(key) for key in list(files) if key.startswith(start) and key.endswith(end)]
            if names:
                await self.hass.async_add_executor_job(
                    _remove_files, [os.path.join(manager.cache_dir, name) for name in names])

        async_call_later(self.hass, SECOND_VOICE_SAVED_SECONDS, HassJob(forget, cancel_on_shutdown=True))

    async def async_get_tts_audio(self, message: str, language: str,
                                  options: dict[str, Any]) -> tts.TtsAudioType:
        data = self._entry.runtime_data
        settings = data.settings
        matched = data.resolve(language)
        if matched is None:
            raise HomeAssistantError(f"Language {language} is not set up in Speech Fallback")
        locale, cfg = matched
        voice = options.get(tts.ATTR_VOICE) or cfg.get(CONF_AZURE_VOICE)
        engine = cfg.get(CONF_FALLBACK_TTS)
        if engine == self.entity_id:
            engine = None

        async def log(used: str, azure_ms: int | str, local_ms: int | str, reason: str) -> None:
            """Only when the second choice spoke: why the first one didn't, never the text."""
            if settings[CONF_LOG_ENABLED]:
                await async_log(self.hass, settings[CONF_LOG_PATH], "tts", locale, used, azure_ms, local_ms,
                                *((f"{len(message)} chars", f"[{reason}]") if used == "azure" else
                                  (f"[{reason}]", f"{len(message)} chars")))

        local_failed: str | None = None
        local_ms: int | str = ""
        if engine and settings[CONF_TTS_FIRST] == FIRST_LOCAL:
            start = time.monotonic()
            try:
                async with asyncio.timeout(LOCAL_TTS_TIMEOUT):
                    ext, audio = await self._local_audio(engine, message, locale, cfg)
                if audio:
                    return ext, audio
                local_failed = "empty audio"
            except Exception as err:  # noqa: BLE001 - that is what Azure is there for
                local_failed = type(err).__name__
            local_ms = int((time.monotonic() - start) * 1000)
            _LOGGER.warning("The local text-to-speech %s failed (%s); asking Azure", engine, local_failed)

        start = time.monotonic()
        try:
            if not voice:
                raise AzureError("no voice set", outage=False)
            spoken = apply_rules(message, cfg.get(CONF_PRONUNCIATIONS))
            audio = await data.azure.synthesize(spoken, locale, voice, settings[CONF_AZURE_TTS_TIMEOUT])
            if local_failed:
                self._second_voice_spoke(message)
                await log("azure", int((time.monotonic() - start) * 1000), local_ms, local_failed)
            return "mp3", audio
        except AzureAuthError as err:
            reason = str(err)
            self._entry.async_start_reauth(self.hass)
        except AzureError as err:
            reason = str(err)
        except Exception as err:  # noqa: BLE001 - never leave Assist silent because of Azure
            reason = type(err).__name__
            _LOGGER.exception("Azure text-to-speech failed")
        azure_ms = "" if reason == AzureSkipped().args[0] else int((time.monotonic() - start) * 1000)

        if local_failed:
            raise HomeAssistantError(f"The local text-to-speech failed ({local_failed}) and Azure too ({reason})")
        if not engine:
            raise HomeAssistantError(f"Azure text-to-speech failed ({reason}) and {locale} has no fallback")
        _LOGGER.debug("Azure text-to-speech failed (%s); using %s", reason, engine)
        start = time.monotonic()
        ext, audio = await self._local_audio(engine, message, locale, cfg)
        self._second_voice_spoke(message)
        await log("fallback", azure_ms, int((time.monotonic() - start) * 1000), reason)
        return ext, audio

    async def _local_audio(self, engine: str, message: str, locale: str, cfg: dict[str, Any]) -> tts.TtsAudioType:
        voice = cfg.get(CONF_FALLBACK_TTS_VOICE)
        language = cfg.get(CONF_FALLBACK_TTS_LANGUAGE)
        if not language:  # the engine's own spelling, e.g. 'pt_PT' for Piper
            instance = get_engine_instance(self.hass, engine)
            language = engine_language(getattr(instance, "supported_languages", None), locale)
        media_id = tts.generate_media_source_id(
            self.hass, message, engine=engine, language=language,
            options={tts.ATTR_VOICE: voice} if voice else None)
        return await tts.async_get_media_source_audio(self.hass, media_id)

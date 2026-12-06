"""Speech-to-text: Azure first, the language's fallback engine when Azure fails."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable
import dataclasses
import logging
import time

from homeassistant.components import stt
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SpeechFallbackConfigEntry
from .azure import AzureAuthError, AzureError, AzureSkipped, pcm_to_wav
from .const import (
    CONF_AZURE_STT_TIMEOUT,
    CONF_FALLBACK_STT,
    CONF_FALLBACK_STT_LANGUAGE,
    CONF_LOCAL_STT_TIMEOUT,
    CONF_LOG_ENABLED,
    CONF_LOG_PATH,
    CONF_PARALLEL_LOCAL_STT,
    base_language,
    engine_language,
    language_variants,
)
from .log import async_log

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: SpeechFallbackConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AzureFirstSTT(entry)])


async def _replay(chunks: list[bytes]):
    for chunk in chunks:
        yield chunk


class AzureFirstSTT(stt.SpeechToTextEntity):
    _attr_has_entity_name = True
    _attr_name = "Azure first, local fallback STT"

    def __init__(self, entry: SpeechFallbackConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_stt"  # unchanged since 0.1.0

    @property
    def supported_languages(self) -> list[str]:
        return language_variants(self._entry.runtime_data.locales)

    @property
    def supported_formats(self) -> list[stt.AudioFormats]:
        return [stt.AudioFormats.WAV]

    @property
    def supported_codecs(self) -> list[stt.AudioCodecs]:
        return [stt.AudioCodecs.PCM]

    @property
    def supported_bit_rates(self) -> list[stt.AudioBitRates]:
        return [stt.AudioBitRates.BITRATE_16]

    @property
    def supported_sample_rates(self) -> list[stt.AudioSampleRates]:
        return [stt.AudioSampleRates.SAMPLERATE_16000]

    @property
    def supported_channels(self) -> list[stt.AudioChannels]:
        return [stt.AudioChannels.CHANNEL_MONO]

    async def _fallback(self, entity_id: str, metadata: stt.SpeechMetadata, locale: str, language: str | None,
                        chunks: list[bytes]) -> tuple[stt.SpeechResult, int]:
        engine = stt.async_get_speech_to_text_entity(self.hass, entity_id)
        if engine is None or engine is self:
            raise RuntimeError(f"{entity_id} not found")
        # Say the language the way that engine spells it ('pt' for Whisper), unless set by hand.
        language = language or engine_language(getattr(engine, "supported_languages", None), locale)
        metadata = dataclasses.replace(metadata, language=language or base_language(locale))
        start = time.monotonic()
        result = await asyncio.wait_for(engine.internal_async_process_audio_stream(metadata, _replay(chunks)),
                                        self._entry.runtime_data.settings[CONF_LOCAL_STT_TIMEOUT])
        return result, int((time.monotonic() - start) * 1000)

    async def async_process_audio_stream(self, metadata: stt.SpeechMetadata,
                                         stream: AsyncIterable[bytes]) -> stt.SpeechResult:
        data = self._entry.runtime_data
        settings = data.settings
        chunks = [chunk async for chunk in stream]  # Assist ends the stream when you stop talking
        matched = data.resolve(metadata.language)
        if matched is None:
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        locale, cfg = matched

        fallback_id = cfg.get(CONF_FALLBACK_STT)
        fallback_task: asyncio.Task | None = None

        def start_fallback() -> asyncio.Task | None:
            nonlocal fallback_task
            if fallback_id and fallback_task is None:
                fallback_task = self.hass.async_create_task(
                    self._fallback(fallback_id, metadata, locale, cfg.get(CONF_FALLBACK_STT_LANGUAGE), chunks), eager_start=True)
            return fallback_task

        if settings[CONF_PARALLEL_LOCAL_STT] and not data.azure.skipping:
            start_fallback()  # a failure then costs no extra wait

        azure_text = azure_err = None
        start = time.monotonic()
        try:
            wav = pcm_to_wav(b"".join(chunks), int(metadata.sample_rate), 2, int(metadata.channel))
            azure_text = await data.azure.recognize(wav, locale, int(metadata.sample_rate),
                                                    settings[CONF_AZURE_STT_TIMEOUT])
        except asyncio.CancelledError:  # Assist gave up: don't leave the fallback running
            if fallback_task is not None:
                fallback_task.cancel()
            raise
        except AzureAuthError as err:
            azure_err = str(err)
            self._entry.async_start_reauth(self.hass)
        except AzureError as err:
            azure_err = str(err)
        except Exception as err:  # noqa: BLE001 - never break Assist because of Azure
            azure_err = type(err).__name__
            _LOGGER.exception("Azure speech-to-text failed")
        azure_ms = int((time.monotonic() - start) * 1000)

        async def log(used: str) -> None:
            if not settings[CONF_LOG_ENABLED]:
                return
            fallback_text: str | None = None
            fallback_ms: int | str = ""
            if fallback_task is not None:
                try:
                    res, fallback_ms = await fallback_task
                    fallback_text = res.text if res.result == stt.SpeechResultState.SUCCESS else f"[{res.result}]"
                except Exception as err:  # noqa: BLE001
                    fallback_text = f"[{type(err).__name__}]"
            await async_log(self.hass, settings[CONF_LOG_PATH], "stt", locale, used,
                            "" if azure_err == AzureSkipped().args[0] else azure_ms,
                            fallback_ms, azure_text or f"[{azure_err}]", fallback_text)

        if azure_text:
            if fallback_task is not None and not settings[CONF_LOG_ENABLED]:
                fallback_task.add_done_callback(lambda t: t.cancelled() or t.exception())
                fallback_task.cancel()
            self.hass.async_create_background_task(log("azure"), "speech_fallback stt log")
            return stt.SpeechResult(azure_text, stt.SpeechResultState.SUCCESS)

        task = start_fallback()
        if task is None:
            _LOGGER.debug("Azure speech-to-text gave nothing (%s) and %s has no fallback", azure_err, locale)
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        _LOGGER.debug("Azure speech-to-text gave nothing (%s); using %s", azure_err, fallback_id)
        try:
            result, _ = await task
        except Exception:  # noqa: BLE001
            _LOGGER.exception("The fallback speech-to-text %s failed too", fallback_id)
            result = stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        if result.result == stt.SpeechResultState.SUCCESS and not (result.text or "").strip():
            result = stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        self.hass.async_create_background_task(log("fallback"), "speech_fallback stt log")
        return result

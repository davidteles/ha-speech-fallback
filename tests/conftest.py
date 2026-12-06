"""Fixtures: a fake Azure Speech (mocked HTTP) and fake fallback engines.

Azure is faked at the HTTP level (``aioclient_mock``), so the real request code
in ``azure.py`` runs. The fallback engines are faked at Home Assistant's API
(``stt.async_get_speech_to_text_entity`` and the tts media-source helpers), so the
tests see exactly which engine, language and voice the integration asked for.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.components import stt, tts
from homeassistant.core import HomeAssistant

from custom_components.speech_fallback.const import (
    CONF_API_KEY, CONF_AZURE_VOICE, CONF_FALLBACK_STT, CONF_FALLBACK_TTS, CONF_FALLBACK_TTS_LANGUAGE,
    CONF_FALLBACK_TTS_VOICE, CONF_LANGUAGES, CONF_REGION, DOMAIN,
)

REGION = "testregion"
KEY = "test-key-not-real"
STT_URL = f"https://{REGION}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"
TTS_URL = f"https://{REGION}.tts.speech.microsoft.com/cognitiveservices/v1"
VOICES_URL = f"https://{REGION}.tts.speech.microsoft.com/cognitiveservices/voices/list"
TOKEN_URL = f"https://{REGION}.api.cognitive.microsoft.com/sts/v1.0/issueToken"

VOICES = [
    {"ShortName": "en-US-AvaNeural", "Locale": "en-US", "LocalName": "Ava", "Gender": "Female"},
    {"ShortName": "en-US-AndrewNeural", "Locale": "en-US", "LocalName": "Andrew", "Gender": "Male"},
    {"ShortName": "pt-PT-RaquelNeural", "Locale": "pt-PT", "LocalName": "Raquel", "Gender": "Female"},
    {"ShortName": "pt-PT-DuarteNeural", "Locale": "pt-PT", "LocalName": "Duarte", "Gender": "Male"},
    {"ShortName": "pt-BR-FranciscaNeural", "Locale": "pt-BR", "LocalName": "Francisca", "Gender": "Female"},
    {"ShortName": "de-DE-SeraphinaMultilingualNeural", "Locale": "de-DE", "LocalName": "Seraphina"},
    {"ShortName": "de-DE-KatjaNeural", "Locale": "de-DE", "LocalName": "Katja", "Gender": "Female"},
]

LANGUAGES = {
    "en-US": {CONF_AZURE_VOICE: "en-US-AvaNeural", CONF_FALLBACK_STT: "stt.local_whisper",
              CONF_FALLBACK_TTS: "tts.local_piper", CONF_FALLBACK_TTS_LANGUAGE: "en_US",
              CONF_FALLBACK_TTS_VOICE: "en_US-test-medium"},
    "pt-PT": {CONF_AZURE_VOICE: "pt-PT-RaquelNeural"},  # Azure only, no fallback
}

STT_ENTITY = "stt.azure_first_local_fallback_stt"
TTS_ENTITY = "tts.azure_first_local_fallback_tts"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@dataclass
class FakeLocalSTT:
    """Stands in for e.g. a local Whisper entity."""

    text: str = "turn on the kitchen light"
    calls: list[stt.SpeechMetadata] = field(default_factory=list)
    audio: list[bytes] = field(default_factory=list)

    async def internal_async_process_audio_stream(self, metadata, stream) -> stt.SpeechResult:
        self.calls.append(metadata)
        self.audio.append(b"".join([c async for c in stream]))
        return stt.SpeechResult(self.text, stt.SpeechResultState.SUCCESS)


@dataclass
class FakeLocalTTS:
    """Records what the integration asked the fallback text-to-speech for."""

    requests: list[dict[str, Any]] = field(default_factory=list)


@pytest.fixture
def local_stt(monkeypatch) -> FakeLocalSTT:
    fake = FakeLocalSTT()
    real = stt.async_get_speech_to_text_entity

    def get(hass, entity_id):
        return fake if entity_id == "stt.local_whisper" else real(hass, entity_id)

    monkeypatch.setattr(stt, "async_get_speech_to_text_entity", get)
    return fake


@pytest.fixture
def local_tts(monkeypatch) -> FakeLocalTTS:
    fake = FakeLocalTTS()

    def generate(hass, message, engine=None, language=None, options=None, cache=None):
        fake.requests.append({"message": message, "engine": engine, "language": language, "options": options})
        return f"media-source://tts/{engine}"

    async def get_audio(hass, media_id):
        return "wav", b"LOCAL-AUDIO"

    monkeypatch.setattr(tts, "generate_media_source_id", generate)
    monkeypatch.setattr(tts, "async_get_media_source_audio", get_audio)
    return fake


@pytest.fixture
def azure(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Azure answering normally."""
    aioclient_mock.get(VOICES_URL, json=VOICES)
    aioclient_mock.post(TOKEN_URL, text="token")
    aioclient_mock.post(STT_URL, json={"RecognitionStatus": "Success", "DisplayText": "Turn on the kitchen light."})
    aioclient_mock.post(TTS_URL, content=b"AZURE-MP3")
    return aioclient_mock


def azure_calls(mock: AiohttpClientMocker, url: str) -> int:
    return sum(1 for call in mock.mock_calls if str(call[1]).split("?")[0] == url)


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title=f"Azure Speech ({REGION})", unique_id=f"azure_{REGION}",
        data={CONF_API_KEY: KEY, CONF_REGION: REGION}, options={CONF_LANGUAGES: LANGUAGES})
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup(hass: HomeAssistant, entry: MockConfigEntry, azure):
    async def _setup(**options) -> MockConfigEntry:
        if options:
            hass.config_entries.async_update_entry(entry, options={**entry.options, **options})
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return _setup

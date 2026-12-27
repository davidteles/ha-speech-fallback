"""Home Assistant saves spoken sentences. One that the second choice spoke must not be what you hear from then on."""
from __future__ import annotations

from datetime import timedelta
import os

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.components import tts
from homeassistant.components.tts.const import DATA_TTS_MANAGER
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.speech_fallback.const import (
    CONF_DEFAULT_FALLBACK_TTS,
    CONF_SKIP_MINUTES,
    CONF_TTS_FIRST,
    FIRST_LOCAL,
)
from custom_components.speech_fallback.tts import AzureFirstTTS

from .conftest import TTS_ENTITY, TTS_URL

LOCAL = {CONF_DEFAULT_FALLBACK_TTS: "tts.local_piper"}


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """The saved audio goes to a temporary folder."""
    return hass_tmp_config_dir


@pytest.fixture
def local_voice(monkeypatch) -> dict:
    """The fallback voice, without a real engine. Set `works` to False to let it fail."""
    state = {"works": True}

    async def _local_audio(self, engine, message, locale, cfg):
        if not state["works"]:
            raise RuntimeError("engine is down")
        return "mp3", b"LOCAL-AUDIO"

    monkeypatch.setattr(AzureFirstTTS, "_local_audio", _local_audio)
    return state


async def _hear(hass: HomeAssistant, message: str) -> bytes:
    """Speak through Home Assistant's own text-to-speech, with its saved audio."""
    media_id = tts.generate_media_source_id(hass, message, engine=TTS_ENTITY, language="pt-PT", cache=True)
    _, audio = await tts.async_get_media_source_audio(hass, media_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return audio


async def _wait(hass: HomeAssistant, freezer, **delta) -> None:
    freezer.tick(timedelta(**delta))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


def _files(hass: HomeAssistant) -> list[str]:
    return os.listdir(hass.data[DATA_TTS_MANAGER].cache_dir)


def _azure_answers(azure, works: bool) -> None:
    azure.clear_requests()
    azure.post(TTS_URL, **({"content": b"AZURE-MP3"} if works else {"exc": TimeoutError()}))


async def test_the_fallback_voice_is_not_kept(hass: HomeAssistant, setup, azure, local_voice, freezer) -> None:
    await setup(**{**LOCAL, CONF_SKIP_MINUTES: 0})
    _azure_answers(azure, False)
    assert b"LOCAL-AUDIO" in await _hear(hass, "A máquina acabou")
    assert len(_files(hass)) == 1
    await _wait(hass, freezer, minutes=1)
    assert not _files(hass), "also not found again after a restart"
    _azure_answers(azure, True)
    assert b"AZURE-MP3" in await _hear(hass, "A máquina acabou"), "Azure works again: its voice, not the saved one"
    _azure_answers(azure, False)
    await _wait(hass, freezer, minutes=30)
    assert b"AZURE-MP3" in await _hear(hass, "A máquina acabou"), "the good one is saved"


async def test_other_saved_sentences_stay(hass: HomeAssistant, setup, azure, local_voice, freezer) -> None:
    await setup(**{**LOCAL, CONF_SKIP_MINUTES: 0})
    assert b"AZURE-MP3" in await _hear(hass, "Bom dia")
    _azure_answers(azure, False)
    await _hear(hass, "A máquina acabou")
    await _wait(hass, freezer, minutes=30)
    assert b"AZURE-MP3" in await _hear(hass, "Bom dia"), "still saved, so heard without Azure"


async def test_local_first_does_not_keep_the_azure_voice(hass: HomeAssistant, setup, azure, local_voice, freezer) -> None:
    await setup(**{**LOCAL, CONF_TTS_FIRST: FIRST_LOCAL})
    local_voice["works"] = False
    assert b"AZURE-MP3" in await _hear(hass, "A máquina acabou")
    local_voice["works"] = True
    await _wait(hass, freezer, minutes=1)
    assert b"LOCAL-AUDIO" in await _hear(hass, "A máquina acabou")


async def test_another_home_assistant_version_without_that_store(hass: HomeAssistant, setup, azure, local_voice, freezer) -> None:
    """The saved audio is Home Assistant's own business: if it changes, speech goes on."""
    await setup(**LOCAL)
    _azure_answers(azure, False)
    manager = hass.data.pop(DATA_TTS_MANAGER)
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    assert await entity.async_get_tts_audio("A máquina acabou", "pt-PT", {}) == ("mp3", b"LOCAL-AUDIO")
    await _wait(hass, freezer, minutes=1)
    hass.data[DATA_TTS_MANAGER] = manager

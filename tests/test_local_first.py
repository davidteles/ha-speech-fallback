"""Local first, Azure as backup: who is asked, who answers, what is logged."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from homeassistant.components import stt, tts
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from custom_components.speech_fallback import tts as tts_module
from custom_components.speech_fallback.const import (
    CONF_COMPARE_AZURE, CONF_LOCAL_STT_TIMEOUT, CONF_LOG_ENABLED, CONF_LOG_PATH, CONF_STT_FIRST, CONF_TTS_FIRST,
    DEFAULTS, FIRST_AZURE, FIRST_LOCAL,
)

from .conftest import STT_URL, TTS_ENTITY, TTS_URL, azure_calls
from .test_speech import _azure_down, _listen, _say

LOCAL = "turn on the kitchen light"
AZURE = "Turn on the kitchen light."
STT_LOCAL = {CONF_STT_FIRST: FIRST_LOCAL}
TTS_LOCAL = {CONF_TTS_FIRST: FIRST_LOCAL}
LOG = {CONF_LOG_ENABLED: True, CONF_LOG_PATH: "voice/compare.tsv"}


def _break(monkeypatch, local_stt, how: str) -> None:
    async def behave(metadata, stream):
        if how == "raises":
            raise ConnectionError("down")
        if how == "hangs":
            await asyncio.Event().wait()
        if how == "error result":
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        return stt.SpeechResult("  ", stt.SpeechResultState.SUCCESS)

    monkeypatch.setattr(local_stt, "internal_async_process_audio_stream", behave)


async def _rows(hass: HomeAssistant) -> list[list[str]]:
    await hass.async_block_till_done(wait_background_tasks=True)
    return [line.split("\t") for line in Path(hass.config.path("voice/compare.tsv")).read_text().splitlines()[1:]]


def test_azure_first_is_the_default() -> None:
    assert (DEFAULTS[CONF_STT_FIRST], DEFAULTS[CONF_TTS_FIRST], DEFAULTS[CONF_COMPARE_AZURE]) == (
        FIRST_AZURE, FIRST_AZURE, False)


# -- speech-to-text ------------------------------------------------------------------


async def test_stt_local_answers_and_azure_gets_nothing(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup(**STT_LOCAL)
    result = await _listen(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (result.text, result.result) == (LOCAL, stt.SpeechResultState.SUCCESS)
    assert azure_calls(azure, STT_URL) == 0


@pytest.mark.parametrize("how", ["raises", "hangs", "error result", "hears nothing"])
async def test_stt_azure_steps_in(hass: HomeAssistant, setup, azure, local_stt, monkeypatch, how) -> None:
    await setup(**STT_LOCAL, **{CONF_LOCAL_STT_TIMEOUT: 0.05})
    _break(monkeypatch, local_stt, how)
    assert (await _listen(hass)).text == AZURE
    assert azure_calls(azure, STT_URL) == 1


async def test_stt_both_fail_is_an_error(hass: HomeAssistant, setup, azure, local_stt, monkeypatch) -> None:
    await setup(**STT_LOCAL)
    _break(monkeypatch, local_stt, "raises")
    _azure_down(azure, status=500)
    for _ in range(2):
        assert (await _listen(hass)).result == stt.SpeechResultState.ERROR
    assert azure_calls(azure, STT_URL) == 1  # the skip rule still holds


async def test_stt_without_a_local_engine_uses_azure(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup(**STT_LOCAL)
    assert (await _listen(hass, "pt-PT")).text == AZURE
    assert local_stt.calls == []


async def test_stt_cancelled_request_stops_the_local_engine(hass: HomeAssistant, setup, azure, local_stt,
                                                            monkeypatch) -> None:
    await setup(**STT_LOCAL)
    started, stopped = asyncio.Event(), asyncio.Event()

    async def behave(metadata, stream):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(local_stt, "internal_async_process_audio_stream", behave)
    task = hass.async_create_task(_listen(hass))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()
    assert azure_calls(azure, STT_URL) == 0


# -- comparing with Azure ------------------------------------------------------------


async def test_log_alone_does_not_send_audio_to_azure(hass: HomeAssistant, setup, azure, local_stt, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup(**STT_LOCAL, **LOG)
    await _listen(hass)
    row = (await _rows(hass))[0]
    assert (row[3], row[4], row[6], row[7]) == ("fallback", "", "[not asked]", LOCAL)
    assert azure_calls(azure, STT_URL) == 0


async def test_compare_without_the_log_does_not_send_audio(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup(**STT_LOCAL, **{CONF_COMPARE_AZURE: True})
    await _listen(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert azure_calls(azure, STT_URL) == 0


async def test_compare_logs_both_and_uses_the_local_text(hass: HomeAssistant, setup, azure, local_stt,
                                                         tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup(**STT_LOCAL, **LOG, **{CONF_COMPARE_AZURE: True})
    assert (await _listen(hass)).text == LOCAL
    row = (await _rows(hass))[0]
    assert (row[3], row[6], row[7]) == ("fallback", AZURE, LOCAL)
    assert row[4].isdigit() and row[5].isdigit()
    assert azure_calls(azure, STT_URL) == 1


async def test_compare_never_delays_the_answer(hass: HomeAssistant, setup, azure, local_stt, monkeypatch,
                                               tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    entry = await setup(**STT_LOCAL, **LOG, **{CONF_COMPARE_AZURE: True})
    gate = asyncio.Event()

    async def recognize(*args):
        await gate.wait()
        return AZURE

    monkeypatch.setattr(entry.runtime_data.azure, "recognize", recognize)
    result = await asyncio.wait_for(_listen(hass), 2)  # Azure hasn't answered yet
    assert result.text == LOCAL
    gate.set()
    assert (await _rows(hass))[0][6] == AZURE


async def test_compare_asks_azure_once_when_local_fails(hass: HomeAssistant, setup, azure, local_stt, monkeypatch,
                                                        tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup(**STT_LOCAL, **LOG, **{CONF_COMPARE_AZURE: True})
    _break(monkeypatch, local_stt, "raises")
    assert (await _listen(hass)).text == AZURE
    row = (await _rows(hass))[0]
    assert (row[3], row[6], row[7]) == ("azure", AZURE, "[ConnectionError]")
    assert azure_calls(azure, STT_URL) == 1


# -- text-to-speech ------------------------------------------------------------------


async def test_tts_local_speaks_and_azure_gets_nothing(hass: HomeAssistant, setup, azure, local_tts) -> None:
    await setup(**TTS_LOCAL)
    assert await _say(hass, "Hello", "en-US") == ("wav", b"LOCAL-AUDIO")
    assert azure_calls(azure, TTS_URL) == 0


@pytest.mark.parametrize("how", ["raises", "hangs", "empty"])
async def test_tts_azure_steps_in(hass: HomeAssistant, setup, azure, local_tts, monkeypatch, tmp_path, how) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup(**TTS_LOCAL, **LOG)

    async def get_audio(hass, media_id):
        if how == "raises":
            raise HomeAssistantError("down")
        if how == "hangs":
            await asyncio.Event().wait()
        return "wav", b""

    monkeypatch.setattr(tts, "async_get_media_source_audio", get_audio)
    monkeypatch.setattr(tts_module, "LOCAL_TTS_TIMEOUT", 0.05)
    assert await _say(hass, "Secret", "en-US") == ("mp3", b"AZURE-MP3")
    row = (await _rows(hass))[0]
    assert (row[1], row[3], row[6]) == ("tts", "azure", "6 chars")
    assert "Secret" not in "".join(row)
    _azure_down(azure, status=500)
    with pytest.raises(HomeAssistantError, match="Azure too"):
        await _say(hass, "Hello", "en-US")


async def test_tts_without_a_local_engine_uses_azure(hass: HomeAssistant, setup, azure, local_tts) -> None:
    await setup(**TTS_LOCAL)
    assert await _say(hass, "Olá", "pt-PT") == ("mp3", b"AZURE-MP3")
    assert local_tts.requests == []


async def test_changing_the_first_choice_does_not_reuse_saved_audio(hass: HomeAssistant, setup) -> None:
    await setup(**TTS_LOCAL)
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    assert entity.default_options == {CONF_TTS_FIRST: FIRST_LOCAL}
    assert CONF_TTS_FIRST in entity.supported_options


# -- settings ------------------------------------------------------------------------


async def test_settings_form_saves_the_choices(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "settings"})
    result = await flow.async_configure(result["flow_id"], {CONF_STT_FIRST: FIRST_LOCAL, CONF_COMPARE_AZURE: True})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_STT_FIRST] == FIRST_LOCAL
    assert entry.options[CONF_TTS_FIRST] == FIRST_AZURE  # each has its own choice
    assert entry.options[CONF_COMPARE_AZURE] is True

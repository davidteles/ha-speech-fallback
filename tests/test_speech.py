"""Speech-to-text and text-to-speech against a fake Azure and fake fallback engines."""
from __future__ import annotations

from pathlib import Path

import pytest

from homeassistant.components import stt, tts
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.speech_fallback.const import CONF_LOG_ENABLED, CONF_LOG_PATH, CONF_PARALLEL_LOCAL_STT

from .conftest import STT_ENTITY, STT_URL, TTS_ENTITY, TTS_URL, VOICES_URL, azure_calls

AUDIO = [b"\x01\x00" * 800, b"\x02\x00" * 800]


def _metadata(language: str) -> stt.SpeechMetadata:
    return stt.SpeechMetadata(
        language=language, format=stt.AudioFormats.WAV, codec=stt.AudioCodecs.PCM,
        bit_rate=stt.AudioBitRates.BITRATE_16, sample_rate=stt.AudioSampleRates.SAMPLERATE_16000,
        channel=stt.AudioChannels.CHANNEL_MONO)


async def _stream():
    for chunk in AUDIO:
        yield chunk


async def _listen(hass: HomeAssistant, language: str = "en") -> stt.SpeechResult:
    entity = hass.data["entity_components"]["stt"].get_entity(STT_ENTITY)
    return await entity.async_process_audio_stream(_metadata(language), _stream())


async def _say(hass: HomeAssistant, message: str = "Hello", language: str = "en", **options):
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    return await entity.async_get_tts_audio(message, language, options)


def _azure_down(azure, status: int | None = None, exc: Exception | None = None) -> None:
    azure.clear_requests()
    if exc is not None:
        azure.post(STT_URL, exc=exc)
        azure.post(TTS_URL, exc=exc)
    else:
        azure.post(STT_URL, status=status)
        azure.post(TTS_URL, status=status)


# -- ids and languages ---------------------------------------------------------------


async def test_entities_keep_their_ids(hass: HomeAssistant, setup) -> None:
    """Same unique ids as the first private version, so an existing install keeps its entities."""
    entry = await setup()
    registry = er.async_get(hass)
    assert registry.async_get(STT_ENTITY).unique_id == f"{entry.entry_id}_stt"
    assert registry.async_get(TTS_ENTITY).unique_id == f"{entry.entry_id}_tts"


async def test_languages_offered_in_every_spelling(hass: HomeAssistant, setup) -> None:
    await setup()
    entity = hass.data["entity_components"]["stt"].get_entity(STT_ENTITY)
    for code in ("en-US", "en_US", "en", "pt-PT", "pt_PT", "pt"):
        assert code in entity.supported_languages


# -- speech-to-text ------------------------------------------------------------------


async def test_stt_uses_azure_when_it_answers(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup()
    result = await _listen(hass, "en")
    assert (result.result, result.text) == (stt.SpeechResultState.SUCCESS, "Turn on the kitchen light.")
    # Azure got a WAV in the configured locale; the fallback also ran (in parallel) on the same audio.
    call = next(c for c in azure.mock_calls if str(c[1]).startswith(STT_URL))
    assert "language=en-US" in str(call[1])
    assert call[2][:4] == b"RIFF"
    await hass.async_block_till_done()
    assert local_stt.audio == [b"".join(AUDIO)]
    assert local_stt.calls[0].language == "en"


@pytest.mark.parametrize("failure", [{"status": 500}, {"status": 429}, {"exc": TimeoutError()}])
async def test_stt_falls_back_when_azure_fails(hass: HomeAssistant, setup, azure, local_stt, failure) -> None:
    await setup()
    _azure_down(azure, **failure)
    result = await _listen(hass, "en")
    assert (result.result, result.text) == (stt.SpeechResultState.SUCCESS, "turn on the kitchen light")


async def test_stt_falls_back_when_azure_hears_nothing(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup()
    azure.clear_requests()
    azure.post(STT_URL, json={"RecognitionStatus": "NoMatch"})
    assert (await _listen(hass)).text == "turn on the kitchen light"
    # Hearing nothing isn't an outage: the next request still tries Azure first.
    await _listen(hass)
    assert azure_calls(azure, STT_URL) == 2


async def test_after_an_outage_azure_is_skipped_for_a_while(hass: HomeAssistant, setup, azure, local_stt, local_tts,
                                                            caplog) -> None:
    entry = await setup()
    _azure_down(azure, status=503)
    await _listen(hass)
    await _listen(hass)
    await _listen(hass)
    assert azure_calls(azure, STT_URL) == 1  # only the first request waited for Azure
    assert caplog.text.count("using the fallback engines for the next 5 min") == 1  # logged once
    # Text-to-speech skips Azure too: it's the same resource.
    await _say(hass)
    assert azure_calls(azure, TTS_URL) == 0
    # When the time is up, Azure is tried again and the recovery is logged.
    entry.runtime_data.azure._skip_until = 0.0001
    azure.clear_requests()
    azure.post(STT_URL, json={"RecognitionStatus": "Success", "DisplayText": "Back."})
    assert (await _listen(hass)).text == "Back."
    assert "Azure Speech is answering again" in caplog.text


async def test_skip_can_be_turned_off(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup(skip_minutes=0)
    _azure_down(azure, status=503)
    await _listen(hass)
    await _listen(hass)
    assert azure_calls(azure, STT_URL) == 2


async def test_stt_fallback_waits_when_not_run_in_parallel(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup(**{CONF_PARALLEL_LOCAL_STT: False})
    await _listen(hass)
    await hass.async_block_till_done()
    assert local_stt.calls == []  # Azure answered, so the fallback never ran
    _azure_down(azure, status=500)
    assert (await _listen(hass)).text == "turn on the kitchen light"


async def test_stt_without_fallback_reports_an_error(hass: HomeAssistant, setup, azure, local_stt) -> None:
    await setup()
    _azure_down(azure, status=500)
    result = await _listen(hass, "pt-PT")
    assert result.result == stt.SpeechResultState.ERROR
    assert local_stt.calls == []


async def test_any_azure_language_works_without_setup(hass: HomeAssistant, setup, azure, local_tts) -> None:
    await setup()
    entity = hass.data["entity_components"]["stt"].get_entity(STT_ENTITY)
    assert {"de-DE", "de_DE", "de", "pt-BR"} <= set(entity.supported_languages)
    await _listen(hass, "de")
    assert "language=de-DE" in str(next(c for c in azure.mock_calls if str(c[1]).startswith(STT_URL))[1])
    await _say(hass, "Hallo", "de")
    ssml = next(c for c in azure.mock_calls if str(c[1]) == TTS_URL)[2].decode()
    assert "de-DE-KatjaNeural" in ssml  # automatic voice: a plain one, not the multilingual one


async def test_default_fallbacks_cover_every_language(hass: HomeAssistant, setup, azure, local_stt,
                                                      local_tts) -> None:
    await setup(default_fallback_stt="stt.local_whisper", default_fallback_tts="tts.local_piper")
    _azure_down(azure, status=500)
    assert (await _listen(hass, "de-DE")).text == "turn on the kitchen light"
    assert local_stt.calls[-1].language == "de"  # the fake lists no languages: the short code
    assert await _say(hass, "Hallo", "de") == ("wav", b"LOCAL-AUDIO")
    assert local_tts.requests[-1]["engine"] == "tts.local_piper"


async def test_a_set_up_language_wins_over_another_country(hass: HomeAssistant, setup, azure) -> None:
    """'pt' goes to the customized pt-PT, but an explicit pt-BR stays Brazilian."""
    entry = await setup()
    assert entry.runtime_data.resolve("pt")[0] == "pt-PT"
    assert entry.runtime_data.resolve("pt-BR") == ("pt-BR", {
        "fallback_stt": "", "fallback_tts": "", "azure_voice": "pt-BR-FranciscaNeural"})


async def test_voice_list_is_saved_for_a_start_without_azure(hass: HomeAssistant, entry, aioclient_mock,
                                                             hass_storage) -> None:
    from .conftest import VOICES
    hass_storage[f"speech_fallback.{entry.entry_id}.voices"] = {"version": 1, "key": "x", "data": VOICES}
    aioclient_mock.get(VOICES_URL, exc=TimeoutError())  # Azure is down at startup
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert "de-DE" in entry.runtime_data.locales


async def test_stt_unknown_language_is_an_error(hass: HomeAssistant, setup, azure) -> None:
    await setup()
    assert (await _listen(hass, "xx-XX")).result == stt.SpeechResultState.ERROR
    assert azure_calls(azure, STT_URL) == 0


async def test_refused_key_asks_for_a_new_one(hass: HomeAssistant, setup, azure, local_stt) -> None:
    entry = await setup()
    _azure_down(azure, status=401)
    assert (await _listen(hass)).text == "turn on the kitchen light"
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler("speech_fallback")
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    assert flows[0]["context"]["entry_id"] == entry.entry_id


# -- comparison log ------------------------------------------------------------------


async def test_log_is_off_by_default(hass: HomeAssistant, setup, azure, local_stt, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup()
    await _listen(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not Path(hass.config.path("speech_fallback")).exists()


async def test_log_when_turned_on(hass: HomeAssistant, setup, azure, local_stt, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup(**{CONF_LOG_ENABLED: True, CONF_LOG_PATH: "voice/compare.tsv"})
    await _listen(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    lines = Path(hass.config.path("voice/compare.tsv")).read_text().splitlines()
    assert lines[0].startswith("time_utc\tkind")
    row = lines[1].split("\t")
    assert row[1:4] == ["stt", "en-US", "azure"]
    assert row[6:] == ["Turn on the kitchen light.", "turn on the kitchen light"]


# -- text-to-speech ------------------------------------------------------------------


async def test_tts_uses_azure_with_the_configured_voice(hass: HomeAssistant, setup, azure) -> None:
    await setup()
    assert await _say(hass, "Olá & adeus", "pt") == ("mp3", b"AZURE-MP3")
    ssml = next(c for c in azure.mock_calls if str(c[1]) == TTS_URL)[2].decode()
    assert "xml:lang=\"pt-PT\"" in ssml and "name=\"pt-PT-RaquelNeural\"" in ssml
    assert "Olá &amp; adeus" in ssml


async def test_tts_voice_from_the_pipeline_wins(hass: HomeAssistant, setup, azure) -> None:
    await setup()
    await _say(hass, "Hi", "en", voice="en-US-AndrewNeural")
    ssml = next(c for c in azure.mock_calls if str(c[1]) == TTS_URL)[2].decode()
    assert "en-US-AndrewNeural" in ssml


async def test_tts_falls_back_with_its_own_language_and_voice(hass: HomeAssistant, setup, azure,
                                                              local_tts) -> None:
    await setup()
    _azure_down(azure, exc=TimeoutError())
    assert await _say(hass, "Hello", "en-US") == ("wav", b"LOCAL-AUDIO")
    assert local_tts.requests == [{"message": "Hello", "engine": "tts.local_piper", "language": "en_US",
                                   "options": {tts.ATTR_VOICE: "en_US-test-medium"}}]


async def test_tts_without_fallback_raises(hass: HomeAssistant, setup, azure) -> None:
    await setup()
    _azure_down(azure, status=500)
    with pytest.raises(HomeAssistantError, match="no fallback"):
        await _say(hass, "Olá", "pt")


async def test_tts_voices_come_from_azure(hass: HomeAssistant, setup) -> None:
    await setup()
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    assert [v.voice_id for v in entity.async_get_supported_voices("pt")] == [
        "pt-PT-DuarteNeural", "pt-PT-RaquelNeural"]
    assert entity.async_get_supported_voices("xx") is None

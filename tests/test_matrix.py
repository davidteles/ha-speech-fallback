"""Offline decision matrix for speech-to-text and text-to-speech, EN and PT-PT.

Azure is faked at the aiohttp session level so the real request code in azure.py
runs, including the total timeout (enforced here the way aiohttp does: the whole
request must finish within ClientTimeout.total). Timing is driven by asyncio
events and short configured timeouts, never by real 5-second waits. All text is
synthetic.
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp
import pytest

from homeassistant.components import stt, tts
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.speech_fallback.const import (
    CONF_AZURE_STT_TIMEOUT, CONF_AZURE_TTS_TIMEOUT, CONF_DEFAULT_FALLBACK_STT, CONF_DEFAULT_FALLBACK_TTS,
    CONF_LANGUAGES, CONF_LOCAL_STT_TIMEOUT, CONF_LOG_ENABLED, CONF_LOG_PATH, CONF_SKIP_MINUTES,
)

from .conftest import STT_ENTITY, TTS_ENTITY

WINDOW = 0.3  # the Azure speech-to-text "preference window" for these tests (5 s in production)
LANGS = [("en", "en-US", "en", "en_US"), ("pt", "pt-PT", "pt", "pt_PT")]
TEXT = {"en": ("Turn on the hall light.", "turn on the hall light"),
        "pt": ("Liga a luz do corredor.", "liga a luz do corredor")}
CHUNKS = [b"\x01\x00" * 400, b"\x02\x00" * 400, b"\x03\x00" * 400]


# -- fakes ---------------------------------------------------------------------------


class _Resp:
    def __init__(self, status: int, body: Any) -> None:
        self.status, self._body = status, body

    async def json(self, content_type=None):
        return self._body

    async def read(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _Ctx:
    def __init__(self, coro, timeout) -> None:
        self._coro, self._timeout = coro, timeout

    async def __aenter__(self):
        return await asyncio.wait_for(self._coro, self._timeout.total if self._timeout else None)

    async def __aexit__(self, *exc):
        return False


@dataclass
class FakeAzure:
    """Each request runs ``stt``/``tts`` (async (url, params, data) -> _Resp) under the request's total timeout."""

    stt: Any = None
    tts: Any = None
    calls: list[dict] = field(default_factory=list)

    def post(self, url, params=None, data=None, headers=None, timeout=None):
        kind = "stt" if ".stt." in url else "tts"
        self.calls.append({"kind": kind, "params": params or {}, "data": data})
        return _Ctx(getattr(self, kind)(url, params, data), timeout)


def azure_text(text: str, delay: float = 0.0, gate: asyncio.Event | None = None):
    async def run(url, params, data):
        if gate is not None:
            await gate.wait()
        await asyncio.sleep(delay)
        return _Resp(200, {"RecognitionStatus": "Success", "DisplayText": text})
    return run


def azure_status(status: int, body: Any = None):
    async def run(url, params, data):
        return _Resp(status, body if body is not None else {})
    return run


def azure_never():
    async def run(url, params, data):
        await asyncio.Event().wait()
    return run


@dataclass
class FakeWhisper:
    supported_languages: list[str] = field(default_factory=lambda: ["en", "pt"])
    behavior: Any = None  # async (language, audio) -> SpeechResult
    calls: list[tuple[str, bytes]] = field(default_factory=list)
    cancelled: int = 0
    finished: int = 0

    async def internal_async_process_audio_stream(self, metadata, stream):
        audio = b"".join([c async for c in stream])
        self.calls.append((metadata.language, audio))
        try:
            result = await self.behavior(metadata.language, audio)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        self.finished += 1
        return result


def whisper_text(delay: float = 0.0, text: str | None = None):
    async def run(language, audio):
        await asyncio.sleep(delay)
        return stt.SpeechResult(text if text is not None else TEXT[language][1], stt.SpeechResultState.SUCCESS)
    return run


def whisper_never():
    async def run(language, audio):
        await asyncio.Event().wait()
    return run


def whisper_raises():
    async def run(language, audio):
        raise ConnectionError("wyoming down")
    return run


@pytest.fixture
def whisper(monkeypatch) -> FakeWhisper:
    fake = FakeWhisper(behavior=whisper_text())
    real = stt.async_get_speech_to_text_entity
    monkeypatch.setattr(stt, "async_get_speech_to_text_entity",
                        lambda hass, eid: fake if eid == "stt.local_whisper" else real(hass, eid))
    return fake


@dataclass
class FakePiper:
    supported_languages: list[str] = field(default_factory=lambda: ["en_US", "pt_PT"])
    requests: list[dict] = field(default_factory=list)
    fail: bool = False


@pytest.fixture
def piper(monkeypatch) -> FakePiper:
    fake = FakePiper()

    def generate(hass, message, engine=None, language=None, options=None, cache=None):
        fake.requests.append({"engine": engine, "language": language, "options": options})
        return f"media-source://tts/{engine}"

    async def get_audio(hass, media_id):
        if fake.fail:
            raise HomeAssistantError("piper down")
        return "wav", b"PIPER-AUDIO"

    monkeypatch.setattr(tts, "generate_media_source_id", generate)
    monkeypatch.setattr(tts, "async_get_media_source_audio", get_audio)
    monkeypatch.setattr("custom_components.speech_fallback.tts.get_engine_instance", lambda hass, e: fake)
    return fake


@pytest.fixture
async def rig(hass: HomeAssistant, setup, whisper, piper):
    """Both languages Azure-first with Whisper/Piper fallbacks (defaults), short Azure window, fake Azure."""
    async def _rig(**options) -> FakeAzure:
        entry = await setup(**{CONF_LANGUAGES: {}, CONF_DEFAULT_FALLBACK_STT: "stt.local_whisper",
                               CONF_DEFAULT_FALLBACK_TTS: "tts.local_piper", CONF_AZURE_STT_TIMEOUT: WINDOW,
                               CONF_AZURE_TTS_TIMEOUT: WINDOW, CONF_LOCAL_STT_TIMEOUT: 2.0,
                               CONF_SKIP_MINUTES: 0, **options})
        fake = FakeAzure()
        entry.runtime_data.azure._session = fake
        return fake
    return _rig


def _meta(language: str) -> stt.SpeechMetadata:
    return stt.SpeechMetadata(language=language, format=stt.AudioFormats.WAV, codec=stt.AudioCodecs.PCM,
                              bit_rate=stt.AudioBitRates.BITRATE_16,
                              sample_rate=stt.AudioSampleRates.SAMPLERATE_16000,
                              channel=stt.AudioChannels.CHANNEL_MONO)


async def _chunks(chunks=CHUNKS):
    for c in chunks:
        yield c


async def listen(hass, language, chunks=CHUNKS) -> stt.SpeechResult:
    entity = hass.data["entity_components"]["stt"].get_entity(STT_ENTITY)
    return await entity.async_process_audio_stream(_meta(language), _chunks(chunks))


async def say(hass, message, language, **options):
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    return await entity.async_get_tts_audio(message, language, options)


def ok(result: stt.SpeechResult) -> tuple:
    return result.result, result.text


S = stt.SpeechResultState.SUCCESS
E = stt.SpeechResultState.ERROR
LANG = pytest.mark.parametrize(("lang", "locale", "whisper_lang", "piper_lang"), LANGS)


# -- speech-to-text ------------------------------------------------------------------


@LANG
async def test_azure_in_window_wins_and_both_get_the_audio(hass, rig, whisper, lang, locale, whisper_lang,
                                                           piper_lang) -> None:
    azure = await rig()
    azure.stt = azure_text(TEXT[lang][0])
    assert ok(await listen(hass, lang)) == (S, TEXT[lang][0])
    await hass.async_block_till_done()
    pcm = b"".join(CHUNKS)
    [call] = azure.calls
    assert call["params"]["language"] == locale                    # right locale to Azure
    assert call["data"][:4] == b"RIFF" and call["data"].endswith(pcm)  # every chunk, as WAV
    assert whisper.calls == [(whisper_lang, pcm)]                  # every chunk, right language to Whisper


@LANG
async def test_whisper_first_but_azure_in_window_still_wins(hass, rig, whisper, lang, locale, whisper_lang,
                                                            piper_lang) -> None:
    azure = await rig()
    whisper.behavior = whisper_text(0)
    azure.stt = azure_text(TEXT[lang][0], delay=WINDOW / 3)
    assert ok(await listen(hass, lang)) == (S, TEXT[lang][0])
    assert whisper.finished == 1


@LANG
async def test_azure_misses_the_window_whisper_wins_and_late_azure_is_ignored(hass, rig, whisper, lang, locale,
                                                                              whisper_lang, piper_lang) -> None:
    azure = await rig()
    gate = asyncio.Event()
    azure.stt = azure_text("LATE AZURE TEXT", gate=gate)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    result = await listen(hass, lang)
    assert ok(result) == (S, TEXT[lang][1])
    assert WINDOW <= loop.time() - t0 < WINDOW + 0.2               # waited the window, no longer
    gate.set()                                                     # Azure "answers" late
    await hass.async_block_till_done()
    assert ok(result) == (S, TEXT[lang][1]) and len(azure.calls) == 1  # no replacement, no retry


@LANG
@pytest.mark.parametrize("reply", [azure_status(500), azure_status(429),
                                   azure_status(200, {"RecognitionStatus": "NoMatch"}),
                                   azure_status(200, {"RecognitionStatus": "Success", "DisplayText": ""}),
                                   azure_status(200, {"RecognitionStatus": "Success", "DisplayText": "   "})],
                         ids=["500", "429", "nomatch", "empty", "whitespace"])
async def test_azure_error_or_empty_uses_whisper_without_waiting_the_window(hass, rig, whisper, reply, lang,
                                                                            locale, whisper_lang,
                                                                            piper_lang) -> None:
    azure = await rig()
    azure.stt = reply
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    assert ok(await listen(hass, lang)) == (S, TEXT[lang][1])
    assert loop.time() - t0 < WINDOW / 2                           # a quick Azure error doesn't wait the window
    assert len(azure.calls) == 1


@LANG
async def test_whisper_fails_azure_still_works(hass, rig, whisper, lang, locale, whisper_lang, piper_lang) -> None:
    azure = await rig()
    whisper.behavior = whisper_raises()
    azure.stt = azure_text(TEXT[lang][0])
    assert ok(await listen(hass, lang)) == (S, TEXT[lang][0])
    await hass.async_block_till_done()


@LANG
@pytest.mark.parametrize("local", ["raises", "error", "empty", "slow"])
async def test_neither_engine_gives_text_is_one_clear_error(hass, rig, whisper, local, lang, locale, whisper_lang,
                                                            piper_lang) -> None:
    azure = await rig()
    azure.stt = azure_status(503)
    whisper.behavior = {
        "raises": whisper_raises(),
        "error": lambda language, audio: asyncio.sleep(0, stt.SpeechResult(None, E)),
        "empty": whisper_text(text="  "),
        "slow": whisper_never(),                                   # hits the 2 s fallback timeout
    }[local]
    result = await asyncio.wait_for(listen(hass, lang), 5)         # never pending forever
    assert result.result == E and not (result.text or "").strip()


async def test_cancelled_request_leaves_no_engine_running(hass, rig, whisper) -> None:
    azure = await rig()
    azure.stt = azure_never()                                      # Assist gives up before Azure answers
    whisper.behavior = whisper_never()
    task = asyncio.ensure_future(listen(hass, "pt"))
    await asyncio.sleep(0.05)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)
    assert whisper.cancelled == 1                                  # the fallback went with it


async def test_azure_win_does_not_leave_whisper_running_when_nobody_reads_it(hass, rig, whisper) -> None:
    azure = await rig()                                            # comparison log off (default)
    whisper.behavior = whisper_never()
    azure.stt = azure_text(TEXT["en"][0])
    assert ok(await listen(hass, "en")) == (S, TEXT["en"][0])
    await asyncio.sleep(0.05)
    assert whisper.cancelled == 1


async def test_two_requests_at_once_keep_their_own_transcripts(hass, rig, whisper) -> None:
    azure = await rig()

    async def by_audio(url, params, data):
        await asyncio.sleep(0.02 if data.endswith(b"\x0a\x00") else 0.0)  # the first request answers last
        return _Resp(200, {"RecognitionStatus": "Success", "DisplayText": f"{params['language']} {len(data)}"})

    azure.stt = by_audio
    first = [b"\x0a\x00" * 100]
    second = [b"\x0b\x00" * 300]
    r1, r2 = await asyncio.gather(listen(hass, "en", first), listen(hass, "pt", second))
    assert r1.text == f"en-US {44 + 200}" and r2.text == f"pt-PT {44 + 600}"
    await hass.async_block_till_done()


# -- text-to-speech ------------------------------------------------------------------


@LANG
async def test_tts_azure_audio_once_without_piper(hass, rig, piper, lang, locale, whisper_lang, piper_lang) -> None:
    azure = await rig()
    azure.tts = azure_status(200, b"AZURE-MP3")
    assert await say(hass, "Olá" if lang == "pt" else "Hello", lang) == ("mp3", b"AZURE-MP3")
    assert len(azure.calls) == 1 and piper.requests == []


@LANG
@pytest.mark.parametrize("reply", [azure_never(), azure_status(500), azure_status(200, b""),
                                   azure_status(200, aiohttp.ClientPayloadError("cut mid-body"))],
                         ids=["timeout", "500", "empty-audio", "cut-mid-audio"])
async def test_tts_azure_failure_uses_piper_in_the_same_language(hass, rig, piper, reply, lang, locale,
                                                                 whisper_lang, piper_lang) -> None:
    azure = await rig()
    azure.tts = reply
    assert await say(hass, "Olá" if lang == "pt" else "Hello", lang) == ("wav", b"PIPER-AUDIO")
    assert [r["language"] for r in piper.requests] == [piper_lang]  # never switches language
    assert len(azure.calls) == 1                                    # no retry


async def test_tts_both_fail_is_one_clear_error(hass, rig, piper) -> None:
    azure = await rig()
    azure.tts = azure_status(503)
    piper.fail = True
    with pytest.raises(HomeAssistantError):
        await say(hass, "Olá", "pt")
    assert len(piper.requests) == 1


# -- comparison log ------------------------------------------------------------------


def _break_log_folder(hass, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "speech_fallback").write_text("a file where the log folder should be")


async def test_unwritable_log_does_not_break_stt(hass, rig, whisper, tmp_path) -> None:
    _break_log_folder(hass, tmp_path)
    azure = await rig(**{CONF_LOG_ENABLED: True, CONF_LOG_PATH: "speech_fallback/compare.tsv"})
    azure.stt = azure_text(TEXT["pt"][0])
    assert ok(await listen(hass, "pt")) == (S, TEXT["pt"][0])
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_unwritable_log_does_not_break_tts_fallback(hass, rig, piper, tmp_path) -> None:
    _break_log_folder(hass, tmp_path)
    azure = await rig(**{CONF_LOG_ENABLED: True, CONF_LOG_PATH: "speech_fallback/compare.tsv"})
    azure.tts = azure_status(503)
    assert await say(hass, "Olá", "pt") == ("wav", b"PIPER-AUDIO")


async def test_log_waits_for_whisper_in_the_background_not_in_the_reply(hass, rig, whisper, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    azure = await rig(**{CONF_LOG_ENABLED: True, CONF_LOG_PATH: "speech_fallback/compare.tsv",
                         CONF_LOCAL_STT_TIMEOUT: 0.5})
    whisper.behavior = whisper_text(delay=0.3)
    azure.stt = azure_text(TEXT["en"][0])
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    assert ok(await listen(hass, "en")) == (S, TEXT["en"][0])
    assert loop.time() - t0 < 0.15                                  # reply didn't wait for Whisper
    await hass.async_block_till_done(wait_background_tasks=True)
    row = Path(hass.config.path("speech_fallback/compare.tsv")).read_text().splitlines()[1].split("\t")
    assert row[3] == "azure" and row[6:] == [TEXT["en"][0], TEXT["en"][1]]

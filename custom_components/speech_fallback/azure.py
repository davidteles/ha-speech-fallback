"""Minimal Azure Speech REST client: short-audio STT, neural TTS and the voice list.

It also holds the "skip Azure for a while" rule: after an outage (no network,
timeout, rate limit, server error or a refused key) the entities go straight to
the fallback engines for a few minutes instead of waiting for Azure every time.
"""

from __future__ import annotations

from collections.abc import Callable
import io
import logging
import time
import wave
from xml.sax.saxutils import escape, quoteattr

import aiohttp

from .const import TTS_FORMAT

_LOGGER = logging.getLogger(__name__)


class AzureError(Exception):
    """Azure did not give a usable answer.

    ``outage`` is True when Azure itself is the problem (network, timeout, quota,
    server error, refused key). It is False when Azure worked but had nothing to
    say, e.g. it heard no speech; that must not make the integration skip Azure.
    """

    def __init__(self, reason: str, *, outage: bool = True) -> None:
        super().__init__(reason)
        self.outage = outage


class AzureAuthError(AzureError):
    """The key was refused (401/403): needs a new key."""


class AzureSkipped(AzureError):
    """Azure is being skipped after a recent outage."""

    def __init__(self) -> None:
        super().__init__("skipped after a recent failure", outage=False)


def pcm_to_wav(pcm: bytes, rate: int, width: int, channels: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _http_error(status: int) -> AzureError:
    if status in (401, 403):
        return AzureAuthError(f"HTTP {status}")
    # 400 is a bad request (e.g. an unknown voice or locale): Azure is fine, the request isn't.
    return AzureError(f"HTTP {status}", outage=status != 400)


class AzureSpeech:
    """One Azure Speech resource (key + region)."""

    def __init__(self, session: aiohttp.ClientSession, key: str, region: str, *,
                 skip_minutes: float = 0, clock: Callable[[], float] = time.monotonic) -> None:
        self._session = session
        self._key = key
        self.region = region
        self.skip_seconds = max(0.0, float(skip_minutes) * 60)
        self._clock = clock
        self._skip_until = 0.0
        self.last_error: str | None = None

    # -- skip rule ------------------------------------------------------------------

    @property
    def skipping(self) -> bool:
        return self._clock() < self._skip_until

    def _check(self) -> None:
        if self.skipping:
            raise AzureSkipped

    def _failed(self, err: AzureError) -> AzureError:
        self.last_error = str(err)
        if err.outage and self.skip_seconds and not self.skipping:
            self._skip_until = self._clock() + self.skip_seconds
            _LOGGER.warning("Azure Speech failed (%s); using the fallback engines for the next %d min",
                            err, round(self.skip_seconds / 60))
        return err

    def _worked(self) -> None:
        if self._skip_until:
            _LOGGER.info("Azure Speech is answering again")
            self._skip_until = 0.0
        self.last_error = None

    # -- requests -------------------------------------------------------------------

    def _headers(self, **extra: str) -> dict[str, str]:
        return {"Ocp-Apim-Subscription-Key": self._key, "User-Agent": "home-assistant-speech-fallback", **extra}

    async def recognize(self, wav: bytes, locale: str, rate: int, timeout: float) -> str:
        self._check()
        url = (f"https://{self.region}.stt.speech.microsoft.com/speech/recognition/"
               f"conversation/cognitiveservices/v1")
        params = {"language": locale, "format": "simple", "profanity": "raw"}
        headers = self._headers(**{"Content-Type": f"audio/wav; codecs=audio/pcm; samplerate={rate}",
                                   "Accept": "application/json"})
        try:
            async with self._session.post(url, params=params, data=wav, headers=headers,
                                          timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    raise self._failed(_http_error(resp.status))
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise self._failed(AzureError(type(err).__name__)) from err
        self._worked()
        status = body.get("RecognitionStatus")
        text = (body.get("DisplayText") or "").strip()
        if status != "Success" or not text:
            raise AzureError(str(status or "no text"), outage=False)
        return text

    async def synthesize(self, text: str, locale: str, voice: str, timeout: float) -> bytes:
        self._check()
        url = f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1"
        ssml = (f"<speak version='1.0' xml:lang={quoteattr(locale)}><voice name={quoteattr(voice)}>"
                f"{escape(text)}</voice></speak>")
        headers = self._headers(**{"Content-Type": "application/ssml+xml", "X-Microsoft-OutputFormat": TTS_FORMAT})
        try:
            async with self._session.post(url, data=ssml.encode(), headers=headers,
                                          timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    raise self._failed(_http_error(resp.status))
                data = await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise self._failed(AzureError(type(err).__name__)) from err
        if not data:
            raise self._failed(AzureError("empty audio"))
        self._worked()
        return data

    async def voices(self, timeout: float = 15) -> list[dict]:
        """Every neural voice of the region: [{'ShortName', 'Locale', 'LocalName', 'Gender', ...}]."""
        url = f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/voices/list"
        try:
            async with self._session.get(url, headers=self._headers(),
                                         timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    raise _http_error(resp.status)
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise AzureError(type(err).__name__) from err
        if not isinstance(body, list):
            raise AzureError("unexpected voice list")
        return [v for v in body if isinstance(v, dict) and v.get("ShortName") and v.get("Locale")]


async def validate_key(session: aiohttp.ClientSession, key: str, region: str) -> str | None:
    """None if the key works in the region, else an error key for the form."""
    url = f"https://{region}.api.cognitive.microsoft.com/sts/v1.0/issueToken"
    try:
        async with session.post(url, headers={"Ocp-Apim-Subscription-Key": key},
                                timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status in (401, 403):
                return "invalid_auth"
            if resp.status != 200:
                return "cannot_connect"
    except (aiohttp.ClientError, TimeoutError):
        return "cannot_connect"
    return None

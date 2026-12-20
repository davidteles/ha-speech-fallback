"""Pronunciation list: what the Azure voice gets, what stays as written, and the options form."""
from __future__ import annotations

import pytest

from homeassistant.components import tts
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.speech_fallback.const import CONF_AZURE_VOICE, CONF_LANGUAGES, CONF_PRONUNCIATIONS
from custom_components.speech_fallback.pronounce import apply_rules, parse_rules

from .conftest import LANGUAGES, TTS_ENTITY, TTS_URL, azure_calls

RULES = "carregar = carregár\nGIF = jiff"


def _with_rules(rules: str, locale: str = "pt-PT") -> dict:
    return {**LANGUAGES, locale: {**LANGUAGES[locale], CONF_PRONUNCIATIONS: rules}}


def _sent(azure) -> list[str]:
    return [call[2].decode() for call in azure.mock_calls if str(call[1]) == TTS_URL]


async def _speak(hass: HomeAssistant, message: str, language: str = "pt-PT", voice: str | None = None):
    """Through Home Assistant's own text-to-speech, so its options check and saved audio take part."""
    media_id = tts.generate_media_source_id(
        hass, message, engine=TTS_ENTITY, language=language,
        options={tts.ATTR_VOICE: voice} if voice else None, cache=False)
    return await tts.async_get_media_source_audio(hass, media_id)


@pytest.mark.parametrize(("message", "rules", "spoken"), [
    ("O carro está a carregar.", RULES, "O carro está a carregár."),
    ("Carregar? CARREGAR!", RULES, "carregár? carregár!"),
    ("Vou descarregar e carregaremos", RULES, "Vou descarregar e carregaremos"),  # whole words only
    ("carregar-se", RULES, "carregár-se"),
    ("Show a gif", RULES, "Show a jiff"),
    ("a b", "a = b\nb = a", "b a"),  # one pass: a result isn't replaced again
    ("New York City", "New York = X\nNew York City = Y", "Y"),  # the longest rule wins
    ("C++ and C", "C++ = see plus plus", "see plus plus and C"),  # no regular expressions
    ("cost", r"cost = \1 \g<0>", r"\1 \g<0>"),
    ("cafe\u0301", "café = caffè", "caffè"),  # accents written in two ways
    ("x", "x = a = b", "a = b"),
    ("Olá", "", "Olá"),
    ("Olá", None, "Olá"),
    ("Olá", "not a rule", "Olá"),  # never silent because of a bad list
])
def test_apply_rules(message: str, rules: str | None, spoken: str) -> None:
    assert apply_rules(message, rules) == spoken


def test_parse_rules() -> None:
    assert parse_rules("\n  GIF =  jiff \n\n") == {"gif": "jiff"}
    for bad in ("GIF", "GIF =", "= jiff", "a = b\nGIF jiff"):
        with pytest.raises(ValueError):
            parse_rules(bad)


async def test_azure_gets_the_respelled_word(hass: HomeAssistant, setup, azure) -> None:
    await setup(**{CONF_LANGUAGES: _with_rules(RULES)})
    for language in ("pt-PT", "pt_PT", "pt"):
        assert (await _speak(hass, f"Está a carregar {language}", language))[1] == b"AZURE-MP3"
    assert all("Está a carregár" in ssml for ssml in _sent(azure)) and len(_sent(azure)) == 3


async def test_a_spoken_form_cannot_add_markup(hass: HomeAssistant, setup, azure) -> None:
    await setup(**{CONF_LANGUAGES: _with_rules("x = </voice><b>")})
    await _speak(hass, "x")
    assert "&lt;/voice&gt;&lt;b&gt;</voice></speak>" in _sent(azure)[0]


async def test_other_languages_and_the_fallback_keep_the_text(hass: HomeAssistant, setup, azure, local_tts) -> None:
    await setup(**{CONF_LANGUAGES: _with_rules("hello = hullo", "en-US")})
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    await entity.async_get_tts_audio("hello", "pt-PT", {})
    assert "hello" in _sent(azure)[0]
    azure.clear_requests()
    azure.post(TTS_URL, exc=TimeoutError())
    await entity.async_get_tts_audio("hello", "en-US", {})
    assert "hullo" in _sent(azure)[0]
    assert local_tts.requests[0]["message"] == "hello"


async def test_a_changed_list_is_heard_straight_away(hass: HomeAssistant, setup, azure) -> None:
    """Home Assistant reuses saved audio for the same sentence; a new list must not get the old audio."""
    entry = await setup()
    voice = "pt-PT-RaquelNeural"
    await _speak(hass, "carregar", voice=voice)
    await _speak(hass, "carregar", voice=voice)
    assert azure_calls(azure, TTS_URL) == 1  # the second time it was saved
    for count, rules in ((2, RULES), (3, "carregar = outra")):
        hass.config_entries.async_update_entry(entry, options={CONF_LANGUAGES: _with_rules(rules)})
        await hass.async_block_till_done()
        await _speak(hass, "carregar", voice=voice)
        await _speak(hass, "carregar", voice=voice)
        assert azure_calls(azure, TTS_URL) == count
    assert "carregár" in _sent(azure)[1] and "outra" in _sent(azure)[2]


async def test_without_a_list_the_saved_audio_stays_valid(hass: HomeAssistant, setup) -> None:
    await setup()
    entity = hass.data["entity_components"]["tts"].get_entity(TTS_ENTITY)
    assert entity.default_options is None
    assert entity.supported_options == [tts.ATTR_VOICE]


async def test_options_form_checks_and_saves_the_list(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "edit_language"})
    result = await flow.async_configure(result["flow_id"], {"language": "pt-PT"})
    form = {CONF_AZURE_VOICE: "pt-PT-DuarteNeural"}
    result = await flow.async_configure(result["flow_id"], {**form, CONF_PRONUNCIATIONS: "carregar carregár"})
    assert result["errors"] == {CONF_PRONUNCIATIONS: "invalid_pronunciations"}
    suggested = {str(key): (key.description or {}).get("suggested_value") for key in result["data_schema"].schema}
    assert suggested[CONF_PRONUNCIATIONS] == "carregar carregár"  # nothing typed is lost
    assert suggested[CONF_AZURE_VOICE] == "pt-PT-DuarteNeural"
    result = await flow.async_configure(result["flow_id"], {**form, CONF_PRONUNCIATIONS: f"{RULES}\n"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_LANGUAGES] == {
        "en-US": LANGUAGES["en-US"], "pt-PT": {**form, CONF_PRONUNCIATIONS: RULES}}

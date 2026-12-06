"""Setup, re-authentication and options."""
from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.speech_fallback.const import (
    CONF_API_KEY, CONF_AZURE_VOICE, CONF_FALLBACK_STT, CONF_LANGUAGES, CONF_LOG_ENABLED, CONF_LOG_PATH,
    CONF_REGION, CONF_SKIP_MINUTES, DOMAIN, engine_language, match_language, normalize_language, pick_locale,
)
from custom_components.speech_fallback.diagnostics import async_get_config_entry_diagnostics

from .conftest import KEY, LANGUAGES, REGION, TOKEN_URL


def test_language_matching() -> None:
    assert normalize_language("pt_pt") == "pt-PT"
    assert normalize_language("zh-hans-cn") == "zh-Hans-CN"
    assert pick_locale(["pt-BR", "pt-PT", "de-DE"], "pt") == "pt-PT"  # the language's home country
    assert pick_locale(["en-AU", "en-GB", "en-US"], "en") == "en-US"
    assert pick_locale(["es-MX", "es-US"], "es") == "es-MX"  # else the first one
    assert pick_locale(["pt-PT"], "pt_pt") == "pt-PT"
    assert pick_locale(["pt-PT"], "de") is None
    assert engine_language(["en", "pt", "de"], "pt-PT") == "pt"  # Whisper style
    assert engine_language(["en_US", "pt_PT"], "pt-PT") == "pt_PT"  # Piper style
    assert engine_language(["fr"], "pt-PT") is None
    assert match_language(LANGUAGES, "pt")[0] == "pt-PT"
    assert match_language(LANGUAGES, "en_US")[0] == "en-US"
    assert match_language(LANGUAGES, "en-GB")[0] == "en-US"  # same base language
    assert match_language(LANGUAGES, "de") is None
    assert match_language({}, "en") is None


async def test_setup_needs_only_key_and_region(hass: HomeAssistant, azure) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: f" {KEY} ", CONF_REGION: " TestRegion "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_API_KEY: KEY, CONF_REGION: REGION}
    assert result["result"].unique_id == f"azure_{REGION}"
    await hass.async_block_till_done()
    # Every Azure language works straight away.
    assert "de-DE" in result["result"].runtime_data.locales


async def test_same_region_twice_is_refused(hass: HomeAssistant, setup) -> None:
    await setup()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: KEY, CONF_REGION: REGION})
    assert result["reason"] == "already_configured"


async def test_setup_rejects_a_bad_key(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.post(TOKEN_URL, status=401)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "wrong", CONF_REGION: REGION})
    assert result["errors"] == {"base": "invalid_auth"}


async def test_setup_rejects_a_region_that_is_not_a_code(hass: HomeAssistant, azure) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: KEY, CONF_REGION: "evil.example/x"})
    assert result["errors"] == {CONF_REGION: "invalid_region"}
    assert not azure.mock_calls  # nothing was sent anywhere


async def test_reauth_stores_the_new_key(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "new-test-key"})
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_KEY] == "new-test-key"


async def test_options_add_a_language(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_language"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"language": "en-US"})
    assert result["errors"] == {"language": "language_exists"}
    hass.config_entries.async_update_entry(entry, options={CONF_LANGUAGES: {"en-US": LANGUAGES["en-US"]}})
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_language"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"language": "pt-PT"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_AZURE_VOICE: "pt-PT-RaquelNeural"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert set(entry.options[CONF_LANGUAGES]) == {"en-US", "pt-PT"}
    await hass.async_block_till_done()
    assert set(entry.runtime_data.languages) == {"en-US", "pt-PT"}  # reloaded with the new options


async def test_options_customize_rejects_unknown_language(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_language"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"language": "xx-XX"})
    assert result["errors"] == {"language": "unknown_language"}


async def test_options_remove_a_language(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "remove_language"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"language": "pt-PT"})
    assert list(entry.options[CONF_LANGUAGES]) == ["en-US"]


async def test_options_settings_check_the_log_path(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "settings"})
    form = {"default_fallback_stt": "stt.local_whisper", "azure_stt_timeout": 5, "azure_tts_timeout": 6, "local_stt_timeout": 20, CONF_SKIP_MINUTES: 10,
            "parallel_local_stt": True, CONF_LOG_ENABLED: True, CONF_LOG_PATH: "../secrets.tsv"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    assert result["errors"] == {CONF_LOG_PATH: "invalid_log_path"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {**form, CONF_LOG_PATH: "x/y.tsv"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SKIP_MINUTES] == 10
    assert entry.options["default_fallback_stt"] == "stt.local_whisper"
    assert entry.options["default_fallback_tts"] == ""  # left empty = Azure only
    assert entry.options[CONF_LANGUAGES] == LANGUAGES  # languages untouched


async def test_diagnostics_never_show_the_key(hass: HomeAssistant, setup) -> None:
    entry = await setup()
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert KEY not in str(diag)
    assert diag["azure"]["voices_loaded"] == 7

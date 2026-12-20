"""Config and options flows.

Setup asks for the Azure Speech key and region, then for the first language.
The options add, change or remove languages and hold the general settings.
The key is only ever typed into Home Assistant; it is not shown again.
"""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .azure import AzureError, AzureSpeech, validate_key
from .const import (
    CONF_API_KEY,
    CONF_AZURE_STT_TIMEOUT,
    CONF_AZURE_TTS_TIMEOUT,
    CONF_AZURE_VOICE,
    CONF_COMPARE_AZURE,
    CONF_DEFAULT_FALLBACK_STT,
    CONF_DEFAULT_FALLBACK_TTS,
    CONF_FALLBACK_STT,
    CONF_FALLBACK_STT_LANGUAGE,
    CONF_FALLBACK_TTS,
    CONF_FALLBACK_TTS_LANGUAGE,
    CONF_FALLBACK_TTS_VOICE,
    CONF_LANGUAGES,
    CONF_LOCAL_STT_TIMEOUT,
    CONF_LOG_ENABLED,
    CONF_LOG_PATH,
    CONF_PARALLEL_LOCAL_STT,
    CONF_PRONUNCIATIONS,
    CONF_REGION,
    CONF_SKIP_MINUTES,
    CONF_STT_FIRST,
    CONF_TTS_FIRST,
    DEFAULTS,
    DOMAIN,
    FIRST_AZURE,
    FIRST_LOCAL,
    normalize_language,
)
from .log import valid_log_path
from .pronounce import parse_rules

CONF_LANGUAGE = "language"
ENGINE_KEYS = (CONF_DEFAULT_FALLBACK_STT, CONF_DEFAULT_FALLBACK_TTS)
REGION_RE = re.compile(r"^[a-z0-9]{3,40}$")


def _region(value: str) -> str:
    return (value or "").strip().lower().replace(" ", "")


def _locales(voices: list[dict]) -> list[str]:
    return sorted({v["Locale"] for v in voices})


def _voice_options(voices: list[dict], locale: str) -> list[SelectOptionDict]:
    out = []
    for v in sorted((v for v in voices if normalize_language(v["Locale"]) == normalize_language(locale)),
                    key=lambda v: v["ShortName"]):
        label = v.get("LocalName") or v.get("DisplayName") or v["ShortName"]
        gender = f", {v['Gender'].lower()}" if v.get("Gender") else ""
        out.append(SelectOptionDict(value=v["ShortName"], label=f"{label} ({v['ShortName']}{gender})"))
    return out


def _own_entities(hass: HomeAssistant, entry_id: str | None) -> list[str]:
    """This integration's own entities, so they can't be picked as their own fallback."""
    if not entry_id:
        return []
    return [e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry_id)]


def _language_schema(voices: list[dict], locale: str, exclude: list[str], current: Mapping[str, Any]) -> vol.Schema:
    voice_opts = _voice_options(voices, locale)

    def opt(key: str) -> vol.Optional:
        value = current.get(key)
        return vol.Optional(key, description={"suggested_value": value} if value else None)

    return vol.Schema({
        opt(CONF_AZURE_VOICE): (
            SelectSelector(SelectSelectorConfig(options=voice_opts, mode=SelectSelectorMode.DROPDOWN,
                                                custom_value=True))
            if voice_opts else TextSelector()),
        opt(CONF_FALLBACK_STT): EntitySelector(EntitySelectorConfig(domain="stt", exclude_entities=exclude)),
        opt(CONF_FALLBACK_STT_LANGUAGE): TextSelector(),
        opt(CONF_FALLBACK_TTS): EntitySelector(EntitySelectorConfig(domain="tts", exclude_entities=exclude)),
        opt(CONF_FALLBACK_TTS_LANGUAGE): TextSelector(),
        opt(CONF_FALLBACK_TTS_VOICE): TextSelector(),
        opt(CONF_PRONUNCIATIONS): TextSelector(TextSelectorConfig(multiline=True)),
    })


def _language_block(user_input: Mapping[str, Any]) -> dict[str, Any]:
    keys = (CONF_AZURE_VOICE, CONF_FALLBACK_STT, CONF_FALLBACK_STT_LANGUAGE, CONF_FALLBACK_TTS,
            CONF_FALLBACK_TTS_LANGUAGE, CONF_FALLBACK_TTS_VOICE, CONF_PRONUNCIATIONS)
    return {k: str(user_input[k]).strip() for k in keys if str(user_input.get(k) or "").strip()}


def _locale_schema(voices: list[dict], taken: list[str]) -> vol.Schema:
    options = [loc for loc in _locales(voices) if loc not in taken]
    return vol.Schema({vol.Required(CONF_LANGUAGE): SelectSelector(SelectSelectorConfig(
        options=options, mode=SelectSelectorMode.DROPDOWN, custom_value=True))})


def _pick_locale(voices: list[dict], value: str) -> str | None:
    """Azure's own spelling of a locale ('pt-pt' -> 'pt-PT'), or None if Azure has no voice for it."""
    want = normalize_language(value)
    return next((loc for loc in _locales(voices) if normalize_language(loc) == want), None)


class SpeechFallbackFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SpeechFallbackOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            region = _region(user_input[CONF_REGION])
            key = user_input[CONF_API_KEY].strip()
            if not REGION_RE.match(region):
                errors[CONF_REGION] = "invalid_region"
            else:
                await self.async_set_unique_id(f"azure_{region}")
                self._abort_if_unique_id_configured()
                error = await validate_key(async_get_clientsession(self.hass), key, region)
                if error:
                    errors["base"] = error
            if not errors:
                return self.async_create_entry(title=f"Azure Speech ({region})",
                                               data={CONF_API_KEY: key, CONF_REGION: region})
        schema = vol.Schema({
            vol.Required(CONF_API_KEY): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Required(CONF_REGION, default=(user_input or {}).get(CONF_REGION, "")): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            error = await validate_key(async_get_clientsession(self.hass), key, entry.data[CONF_REGION])
            if not error:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_API_KEY: key})
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm", errors=errors,
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD))}),
            description_placeholders={"region": entry.data[CONF_REGION]})


class SpeechFallbackOptionsFlow(OptionsFlow):
    """Add, change or remove languages; general settings."""

    def __init__(self) -> None:
        self._voices: list[dict] | None = None
        self._locale = ""

    @property
    def _languages(self) -> dict[str, dict[str, Any]]:
        return dict(self.config_entry.options.get(CONF_LANGUAGES, {}))

    def _save(self, **changes: Any) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    async def _load_voices(self) -> list[dict]:
        if self._voices is None:
            runtime = getattr(self.config_entry, "runtime_data", None)
            self._voices = list(runtime.voices) if runtime and runtime.voices else []
            if not self._voices:
                try:
                    self._voices = await AzureSpeech(
                        async_get_clientsession(self.hass), self.config_entry.data[CONF_API_KEY],
                        self.config_entry.data[CONF_REGION]).voices()
                except AzureError:
                    self._voices = []
        return self._voices

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = ["add_language"]
        if self._languages:
            menu += ["edit_language", "remove_language"]
        menu.append("settings")
        return self.async_show_menu(step_id="init", menu_options=menu,
                                    description_placeholders={"languages": ", ".join(self._languages) or "none"})

    async def async_step_add_language(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        voices = await self._load_voices()
        if not voices:
            return self.async_abort(reason="cannot_connect")
        errors: dict[str, str] = {}
        if user_input is not None:
            locale = _pick_locale(voices, user_input[CONF_LANGUAGE])
            if not locale:
                errors[CONF_LANGUAGE] = "unknown_language"
            elif locale in self._languages:
                errors[CONF_LANGUAGE] = "language_exists"
            else:
                self._locale = locale
                return await self.async_step_language_details()
        return self.async_show_form(step_id="add_language", errors=errors,
                                    data_schema=_locale_schema(voices, list(self._languages)))

    async def async_step_edit_language(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._locale = user_input[CONF_LANGUAGE]
            return await self.async_step_language_details()
        return self.async_show_form(step_id="edit_language", data_schema=vol.Schema({
            vol.Required(CONF_LANGUAGE): SelectSelector(SelectSelectorConfig(options=list(self._languages)))}))

    async def async_step_language_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                parse_rules(user_input.get(CONF_PRONUNCIATIONS))
            except ValueError:
                errors[CONF_PRONUNCIATIONS] = "invalid_pronunciations"
            else:
                languages = self._languages
                languages[self._locale] = _language_block(user_input)
                return self._save(**{CONF_LANGUAGES: languages})
        voices = await self._load_voices()
        schema = _language_schema(voices, self._locale, _own_entities(self.hass, self.config_entry.entry_id),
                                  self._languages.get(self._locale, {}) if user_input is None else user_input)
        return self.async_show_form(step_id="language_details", data_schema=schema, errors=errors,
                                    description_placeholders={"language": self._locale})

    async def async_step_remove_language(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            languages = self._languages
            languages.pop(user_input[CONF_LANGUAGE], None)
            return self._save(**{CONF_LANGUAGES: languages})
        return self.async_show_form(step_id="remove_language", data_schema=vol.Schema({
            vol.Required(CONF_LANGUAGE): SelectSelector(SelectSelectorConfig(options=list(self._languages)))}))

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get(CONF_LOG_ENABLED) and not valid_log_path(user_input.get(CONF_LOG_PATH, "")):
                errors[CONF_LOG_PATH] = "invalid_log_path"
            else:
                # An emptied engine field is missing from the form: that means "no default fallback".
                return self._save(**{k: user_input.get(k, "" if k in ENGINE_KEYS else DEFAULTS[k])
                                     for k in DEFAULTS})
        current = {**DEFAULTS, **{k: v for k, v in self.config_entry.options.items() if k in DEFAULTS}}

        def seconds(maximum: int) -> NumberSelector:
            return NumberSelector(NumberSelectorConfig(min=1, max=maximum, step=0.5, unit_of_measurement="s",
                                                       mode=NumberSelectorMode.BOX))

        exclude = _own_entities(self.hass, self.config_entry.entry_id)

        def engine(key: str, domain: str) -> vol.Optional:
            value = current.get(key)
            return vol.Optional(key, description={"suggested_value": value} if value else None)

        first = SelectSelector(SelectSelectorConfig(options=[FIRST_AZURE, FIRST_LOCAL], translation_key="first",
                                                    mode=SelectSelectorMode.LIST))
        schema = vol.Schema({
            vol.Required(CONF_STT_FIRST, default=current[CONF_STT_FIRST]): first,
            vol.Required(CONF_TTS_FIRST, default=current[CONF_TTS_FIRST]): first,
            engine(CONF_DEFAULT_FALLBACK_STT, "stt"): EntitySelector(
                EntitySelectorConfig(domain="stt", exclude_entities=exclude)),
            engine(CONF_DEFAULT_FALLBACK_TTS, "tts"): EntitySelector(
                EntitySelectorConfig(domain="tts", exclude_entities=exclude)),
            vol.Required(CONF_AZURE_STT_TIMEOUT, default=current[CONF_AZURE_STT_TIMEOUT]): seconds(30),
            vol.Required(CONF_AZURE_TTS_TIMEOUT, default=current[CONF_AZURE_TTS_TIMEOUT]): seconds(30),
            vol.Required(CONF_LOCAL_STT_TIMEOUT, default=current[CONF_LOCAL_STT_TIMEOUT]): seconds(120),
            vol.Required(CONF_SKIP_MINUTES, default=current[CONF_SKIP_MINUTES]): NumberSelector(
                NumberSelectorConfig(min=0, max=60, step=1, unit_of_measurement="min", mode=NumberSelectorMode.BOX)),
            vol.Required(CONF_PARALLEL_LOCAL_STT, default=current[CONF_PARALLEL_LOCAL_STT]): BooleanSelector(),
            vol.Required(CONF_LOG_ENABLED, default=current[CONF_LOG_ENABLED]): BooleanSelector(),
            vol.Required(CONF_LOG_PATH, default=current[CONF_LOG_PATH]): TextSelector(),
            vol.Required(CONF_COMPARE_AZURE, default=current[CONF_COMPARE_AZURE]): BooleanSelector(),
        })
        return self.async_show_form(step_id="settings", data_schema=schema, errors=errors)

"""Constants for Speech Fallback."""

from __future__ import annotations

DOMAIN = "speech_fallback"

# Config entry data (set in the config flow; the key is never logged or shown again).
CONF_API_KEY = "api_key"
CONF_REGION = "region"

# Options: one block per language, plus general settings.
CONF_LANGUAGES = "languages"
CONF_AZURE_VOICE = "azure_voice"
CONF_FALLBACK_STT = "fallback_stt"
CONF_FALLBACK_STT_LANGUAGE = "fallback_stt_language"
CONF_FALLBACK_TTS = "fallback_tts"
CONF_FALLBACK_TTS_LANGUAGE = "fallback_tts_language"
CONF_FALLBACK_TTS_VOICE = "fallback_tts_voice"
CONF_PRONUNCIATIONS = "pronunciations"

CONF_AZURE_STT_TIMEOUT = "azure_stt_timeout"
CONF_AZURE_TTS_TIMEOUT = "azure_tts_timeout"
CONF_LOCAL_STT_TIMEOUT = "local_stt_timeout"
CONF_SKIP_MINUTES = "skip_minutes"
CONF_PARALLEL_LOCAL_STT = "parallel_local_stt"
CONF_LOG_ENABLED = "log_enabled"
CONF_LOG_PATH = "log_path"
CONF_DEFAULT_FALLBACK_STT = "default_fallback_stt"
CONF_DEFAULT_FALLBACK_TTS = "default_fallback_tts"
CONF_STT_FIRST = "stt_first"
CONF_TTS_FIRST = "tts_first"
CONF_COMPARE_AZURE = "compare_azure"

# Which engine is asked first. The other one is only the backup.
FIRST_AZURE = "azure"
FIRST_LOCAL = "local"

DEFAULTS = {
    CONF_DEFAULT_FALLBACK_STT: "",  # used for every language without its own fallback; "" = Azure only
    CONF_DEFAULT_FALLBACK_TTS: "",
    CONF_STT_FIRST: FIRST_AZURE,
    CONF_TTS_FIRST: FIRST_AZURE,
    CONF_COMPARE_AZURE: False,  # local first: Azure hears every command too, only for the comparison log
    CONF_AZURE_STT_TIMEOUT: 5.0,  # seconds after you stop talking; then the fallback text is used
    CONF_AZURE_TTS_TIMEOUT: 6.0,
    CONF_LOCAL_STT_TIMEOUT: 20.0,
    CONF_SKIP_MINUTES: 5,  # after Azure fails, go straight to the fallback for this long (0 = never skip)
    CONF_PARALLEL_LOCAL_STT: True,  # run the fallback STT at the same time, so a failure costs no extra wait
    CONF_LOG_ENABLED: False,  # the comparison log stores what people said: off unless you turn it on
    CONF_LOG_PATH: "speech_fallback/compare.tsv",  # relative to the config folder
}

LOG_HEADER = "time_utc\tkind\tlanguage\tused\tazure_ms\tfallback_ms\tazure\tfallback\n"

LOCAL_TTS_TIMEOUT = 20.0  # local first: after this many seconds Azure speaks instead
SECOND_VOICE_SAVED_SECONDS = 30  # Home Assistant keeps a sentence of the second voice only this long

TTS_FORMAT = "audio-24khz-48kbitrate-mono-mp3"


def normalize_language(code: str | None) -> str:
    """'pt_pt' / 'PT-pt' -> 'pt-PT'; 'en' -> 'en'."""
    parts = (code or "").replace("_", "-").strip().split("-")
    if not parts[0]:
        return ""
    head = parts[0].lower()
    rest = [p.upper() if len(p) == 2 else p.title() if len(p) == 4 else p for p in parts[1:]]
    return "-".join([head, *rest])


def base_language(code: str | None) -> str:
    """'pt-PT' -> 'pt'."""
    return normalize_language(code).split("-")[0]


def match_language(languages: dict[str, dict], requested: str | None) -> tuple[str, dict] | None:
    """The configured language for a request: exact locale first, then the same base language.

    Requests come as 'pt', 'pt-PT' or 'pt_PT' depending on the caller.
    """
    if not languages:
        return None
    want = normalize_language(requested)
    for code, cfg in languages.items():
        if normalize_language(code) == want:
            return code, cfg
    base = base_language(want)
    for code, cfg in languages.items():
        if base_language(code) == base:
            return code, cfg
    return None


def pick_locale(locales: list[str], requested: str | None) -> str | None:
    """The locale to use for a request, from the locales Azure (or an engine) supports.

    Exact match first ('pt_PT' -> 'pt-PT'). For a bare language ('pt'), the
    locale of the language's home country if there is one ('pt-PT', 'de-DE',
    'fr-FR'), 'en-US' for English, else the first one in alphabetical order.
    """
    want = normalize_language(requested)
    if not want:
        return None
    by_norm = {normalize_language(loc): loc for loc in locales}
    if want in by_norm:
        return by_norm[want]
    base = base_language(want)
    same = sorted(norm for norm in by_norm if base_language(norm) == base)
    if not same:
        return None
    for preferred in (f"{base}-{base.upper()}", "en-US" if base == "en" else ""):
        if preferred in same:
            return by_norm[preferred]
    return by_norm[same[0]]


def engine_language(supported: list[str] | None, locale: str) -> str | None:
    """How another engine spells a locale: 'pt-PT', 'pt_PT' or 'pt', whichever it lists.

    None when the engine lists none of them (then its default language is used).
    """
    if not supported:
        return None
    norm = normalize_language(locale)
    for wanted in (norm, base_language(norm)):
        for code in supported:
            if normalize_language(code) == wanted:
                return code
    return None


def language_variants(codes: list[str]) -> list[str]:
    """Every spelling a pipeline might ask for: 'pt-PT', 'pt_PT' and 'pt'."""
    out: list[str] = []
    for code in codes:
        norm = normalize_language(code)
        for variant in (norm, norm.replace("-", "_"), base_language(norm)):
            if variant and variant not in out:
                out.append(variant)
    return out

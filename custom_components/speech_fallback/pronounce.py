"""Pronunciation list: say a word as if it were written another way.

One rule per line, "word = spoken". Only the text sent to the Azure voice changes;
the text Assist shows, and the text the fallback engine speaks, stay as written.
"""

from __future__ import annotations

from functools import lru_cache
import re
import unicodedata


def _nfc(text: str) -> str:
    """One spelling for accents: 'a' + a combining accent becomes the single letter."""
    return unicodedata.normalize("NFC", text)


def parse_rules(text: str | None) -> dict[str, str]:
    """{word in lower case: spoken}. Raises ValueError, with the line, for a line that isn't a rule."""
    rules: dict[str, str] = {}
    for line in _nfc(text or "").splitlines():
        if not line.strip():
            continue
        word, separator, spoken = (part.strip() for part in line.partition("="))
        if not (separator and word and spoken):
            raise ValueError(line.strip())
        rules[word.casefold()] = spoken
    return rules


@lru_cache(maxsize=32)
def _compiled(text: str) -> tuple[dict[str, str], re.Pattern[str]] | None:
    try:
        rules = parse_rules(text)
    except ValueError:  # the options form refuses these; never leave Assist silent because of one
        return None
    if not rules:
        return None
    words = "|".join(re.escape(word) for word in sorted(rules, key=len, reverse=True))  # longest rule wins
    return rules, re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.IGNORECASE)


def apply_rules(message: str, text: str | None) -> str:
    """The message with every listed word respelled: whole words only, any upper or lower case, in one pass."""
    if not text or (compiled := _compiled(text)) is None:
        return message
    rules, pattern = compiled
    return pattern.sub(lambda match: rules.get(match[0].casefold(), match[0]), _nfc(message))

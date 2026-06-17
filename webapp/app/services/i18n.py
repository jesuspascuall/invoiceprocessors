from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

_DEFAULT_LANGUAGE = "en"
_ALLOWED_LANGUAGES = {"es", "en"}
_TRANSLATIONS_DIR = Path(__file__).resolve().parents[2] / "translations"
_LANGUAGE_LABELS = {"es": "Español", "en": "English"}


def _lang_file(language: str) -> Path:
    lang = (language or _DEFAULT_LANGUAGE).split("-")[0].lower()
    return _TRANSLATIONS_DIR / f"{lang}.json"


def _load_language(language: str) -> Dict[str, Any]:
    path = _lang_file(language)
    if not path.exists():
        path = _lang_file(_DEFAULT_LANGUAGE)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def normalize_language(language: Optional[str]) -> Optional[str]:
    if not language:
        return None
    lang = str(language).split("-")[0].lower().strip()
    if lang in _ALLOWED_LANGUAGES:
        return lang
    return None


def allowed_languages() -> Dict[str, str]:
    return dict(_LANGUAGE_LABELS)


@lru_cache(maxsize=4)
def get_translations(language: str | None) -> Dict[str, Any]:
    """
    Load translations for a given language with fallback to the default locale.
    The result is cached to avoid hitting the filesystem on every request.
    """
    lang = normalize_language(language) or _DEFAULT_LANGUAGE
    data = _load_language(lang)
    if lang == _DEFAULT_LANGUAGE:
        return data
    # Merge fallback keys when missing in target language.
    fallback = _load_language(_DEFAULT_LANGUAGE)
    merged: Dict[str, Any] = fallback.copy()
    _deep_merge(merged, data)
    return merged


def _deep_merge(base: Dict[str, Any], override: Mapping[str, Any]) -> None:
    for key, value in override.items():
        if (
            key in base
            and isinstance(base[key], dict)
            and isinstance(value, Mapping)
        ):
            _deep_merge(base[key], value)
        else:
            base[key] = value  # type: ignore[assignment]


def load_translations(language: str | None) -> Dict[str, Any]:
    """Public helper mainly for tests."""
    return get_translations(language)


def translate(lang_code: str | None, key: str, default: str | None = None, **params: Any) -> str:
    value = _resolve_key(get_translations(lang_code), key)
    if value is None:
        value = default if default is not None else key
    if isinstance(value, str) and params:
        try:
            return value.format(**params)
        except Exception:
            return value
    return value if isinstance(value, str) else str(value)


def get_section(language: str | None, section: str) -> Dict[str, Any]:
    data = _resolve_key(get_translations(language), section)
    return data if isinstance(data, dict) else {}


def get_language_label(language: str | None) -> str:
    lang = normalize_language(language) or _DEFAULT_LANGUAGE
    common = get_section(lang, "common")
    if lang == "en":
        return common.get("english") or _LANGUAGE_LABELS["en"]
    return common.get("spanish") or _LANGUAGE_LABELS["es"]


def get_language_options() -> list[dict[str, str]]:
    return [{"code": code, "label": label} for code, label in _LANGUAGE_LABELS.items()]


def _resolve_key(data: Dict[str, Any], dotted_key: str) -> Any:
    current: Any = data
    for part in dotted_key.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
        if current is None:
            return None
    return current

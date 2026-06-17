from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional

_DATE_INPUT_FORMATS: tuple[str, ...] = (
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%Y.%m.%d",
    "%d%m%Y",
    "%Y%m%d",
)


def normalize_string(s: Any) -> str:
    """Standardize string conversion: return stripped string or empty string if None."""
    return ("" if s is None else str(s)).strip()


def normalize_boolean(value: Any) -> Optional[bool]:
    """Convert various values to boolean or None."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        try:
            return bool(int(value))
        except Exception:
            return None
    if isinstance(value, str):
        lowered = value.strip().lower()
        if not lowered:
            return None
        if lowered in {"1", "true", "yes", "si", "sí", "y", "t", "ok", "verified"}:
            return True
        if lowered in {"0", "false", "no", "n", "ko", "pending", "f"}:
            return False
        return None
    return None


def normalize_date_ddmmyyyy(value: Any) -> Any:
    """Return dates normalized as dd/mm/yyyy, leaving other values untouched."""
    if value in (None, ""):
        return value
    if isinstance(value, datetime):
        return value.date().strftime("%d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if not isinstance(value, str):
        return value
    raw = value.strip()
    if not raw:
        return raw
    if re.match(r"^\d{2}/\d{2}/\d{4}$", raw):
        return raw
    try:
        parsed_iso = datetime.fromisoformat(raw)
        return parsed_iso.date().strftime("%d/%m/%Y")
    except ValueError:
        pass
    candidate = raw
    digits = re.sub(r"\D", "", candidate)
    for fmt in _DATE_INPUT_FORMATS:
        try:
            parsed = datetime.strptime(candidate, fmt)
            return parsed.strftime("%d/%m/%Y")
        except ValueError:
            try:
                parsed_digits = datetime.strptime(digits, fmt)
                return parsed_digits.strftime("%d/%m/%Y")
            except ValueError:
                continue
    if len(digits) == 8:
        for fmt in ("%d%m%Y", "%Y%m%d"):
            try:
                parsed = datetime.strptime(digits, fmt)
                return parsed.strftime("%d/%m/%Y")
            except ValueError:
                continue
    return raw


def coerce_int(value: Any) -> Optional[int]:
    """Convert various numeric-like values to integers when feasible."""
    try:
        if value is None:
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str) and value.strip():
            return int(float(value.strip()))
    except Exception:
        return None
    return None


def extract_int_digits(value: Any) -> Optional[int]:
    """Extract digits from a string and convert to int."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        try:
            return int(value)
        except Exception:
            return None
    if isinstance(value, str):
        digits = re.sub(r"[^0-9]", "", value)
        if not digits:
            return None
        try:
            return int(digits)
        except Exception:
            return None
    return None


def maybe_to_dict(obj: Any) -> Optional[Dict[str, Any]]:
    """Try to coerce arbitrary objects into dictionaries when possible."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                payload = fn()
            except Exception:
                continue
            if isinstance(payload, dict):
                return payload
    return None


def is_number(x: Any) -> bool:
    """Check if value is a valid number."""
    try:
        return x is not None and x == x and float(x) is not None
    except Exception:
        return False


def normalize_capitalized_text(value: Any) -> Any:
    """Return text with each word capitalized (first letter upper, rest lower)."""
    if not isinstance(value, str):
        return value
    trimmed = value.strip()
    if not trimmed:
        return trimmed
    lowered = trimmed.lower()
    pattern = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñÀ-ÖØ-öø-ÿ]+", re.UNICODE)

    def _repl(match: re.Match[str]) -> str:
        word = match.group(0)
        if not word:
            return word
        return word[0].upper() + word[1:]

    return pattern.sub(_repl, lowered)


def normalize_percentage(raw: Any) -> Optional[float]:
    """Normalize percentage-like inputs to fractions in the range [0, 1]."""
    try:
        if not is_number(raw):
            return None
        val = float(raw)
        if val > 1.0:
            val = val / 100.0
        if val < 0.0:
            val = 0.0
        if val > 1.0:
            val = 1.0
        return val
    except Exception:
        return None


def normalize_tax_id(value: Any) -> Any:
    """Uppercase, trim and enforce Spanish CIF/NIF prefixes."""
    if not isinstance(value, str):
        return value
    condensed = re.sub(r"[\s\-]", "", value.strip().upper())
    if not condensed:
        return condensed
    if re.fullmatch(r"ES[A-Z][0-9]{8}", condensed):
        return condensed
    if re.fullmatch(r"ES[0-9]{8}[A-Z]", condensed):
        return condensed
    if re.fullmatch(r"[A-Z][0-9]{8}", condensed):
        return f"ES{condensed}"
    if re.fullmatch(r"[0-9]{8}[A-Z]", condensed):
        return f"ES{condensed}"
    return condensed


def normalize_invoice_number(value: Any) -> Optional[str]:
    """Best-effort coercion of invoice numbers from heterogeneous payloads."""
    if value is None:
        return None
    if isinstance(value, str):
        trimmed = value.strip()
        return trimmed or None
    if isinstance(value, (int, float)):
        text = f"{value}".strip()
        return text or None
    if isinstance(value, dict):
        for key in ("invoice_number", "invoiceNumber", "number", "value", "text"):
            if key in value:
                coerced = normalize_invoice_number(value.get(key))
                if coerced:
                    return coerced
        return None
    if isinstance(value, (list, tuple, set)):
        for item in value:
            coerced = normalize_invoice_number(item)
            if coerced:
                return coerced
    return None

# Some countries don't use 5 digits for postal codes. When the app expands to those countries this will need to change.
def normalize_postal_code(value: Any) -> Any:
    """Remove spaces from postal codes."""
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped:
        return stripped
    return re.sub(r"\s+", "", stripped)


def normalize_party_fields(payload: Any) -> Dict[str, Any]:
    """Apply normalization rules to seller/buyer payloads."""
    normalized: Dict[str, Any] = {}
    if isinstance(payload, dict):
        normalized = dict(payload)
    else:
        return normalized

    name_value = normalized.get("name")
    if isinstance(name_value, str):
        stripped = name_value.strip()
        normalized["name"] = stripped.upper() if stripped else stripped

    for key in ("address", "city", "province", "country"):
        current = normalized.get(key)
        if isinstance(current, str):
            stripped = current.strip()
            # Changed from _normalize_capitalized_text to local reference
            normalized[key] = normalize_capitalized_text(stripped) if stripped else stripped

    postal_value = normalized.get("postal_code")
    if isinstance(postal_value, str):
        normalized["postal_code"] = normalize_postal_code(postal_value)
    
    tax_id_value = normalized.get("tax_id")
    if isinstance(tax_id_value, str):
        normalized["tax_id"] = normalize_tax_id(tax_id_value)
    
    return normalized


def coerce_embedding(raw: Any) -> Optional[List[float]]:
    """Try to normalize stored embeddings (lists, tuples or JSON strings) to float lists."""
    if raw is None:
        return None
    if isinstance(raw, list):
        try:
            return [float(x) for x in raw]
        except Exception:
            return None
    if isinstance(raw, tuple):
        try:
            return [float(x) for x in raw]
        except Exception:
            return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
        except Exception:
            try:
                stripped = text.strip("[]")
                parts = [p for p in stripped.split(",") if p.strip()]
                parsed = [float(p) for p in parts]
            except Exception:
                return None
        return coerce_embedding(parsed)
    return None

"""Bounded suggestions for HR. Scan output never populates verified fields."""

import json
import unicodedata
from datetime import date

FIELDS = ("first_name", "middle_name", "last_name", "date_of_birth")
ALLOWED_KEYS = {"readable", *FIELDS}


def normalize_name(value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    normalized = " ".join(unicodedata.normalize("NFC", value).split())
    if not normalized or not any(character.isalpha() for character in normalized):
        return None
    if any(
        not (character.isalpha() or unicodedata.category(character).startswith("M") or character in " '-’")
        for character in normalized
    ):
        return None
    return normalized


def normalize_dob(value):
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value or not 1900 <= parsed.year or parsed > date.today():
        return None
    return value


def agreed_suggestions(readings):
    if isinstance(readings, str):
        if len(readings) > 2500:
            return {}
        try:
            readings = json.loads(readings)
        except ValueError:
            return {}
    if not isinstance(readings, list) or len(readings) != 2:
        return {}
    if any(
        not isinstance(reading, dict) or set(reading) != ALLOWED_KEYS or reading["readable"] is not True
        for reading in readings
    ):
        return {}
    suggestions = {}
    for field in FIELDS:
        normalize = normalize_dob if field == "date_of_birth" else normalize_name
        first, second = (normalize(reading[field]) for reading in readings)
        if first and second and first.casefold() == second.casefold():
            suggestions[field] = first
    return suggestions

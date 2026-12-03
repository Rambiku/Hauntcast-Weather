# services/risk_scale.py
from __future__ import annotations

import math

__all__ = [
    "MIN_LEVEL",
    "MAX_LEVEL",
    "UNKNOWN_LEVEL",
    "MAX_ESTIMATED_LEVEL",
    "senamhi_level",
    "senamhi_river_level",
    "nws_level",
    "senamhi_level_strict",
    "senamhi_river_level_strict",
    "cap_estimated",
]

# --- Skull Scale constants (see .kiro/steering/hazards.md) -----------------

MIN_LEVEL: int = 0
MAX_LEVEL: int = 4
UNKNOWN_LEVEL: int = 2
MAX_ESTIMATED_LEVEL: int = 3

# --- Mapping tables ----------------------------------------------------
# Keys are already normalized (stripped + casefolded). Extending a mapping
# means adding an entry here; extending the module with a new source means
# adding a new table plus a new public function that calls `_lookup`. GDACS
# and USGS magnitude mapping are intentionally out of scope: they are added
# once their respective provider exists.

_SENAMHI_LEVELS: dict[str, int] = {
    "nivel 1": 1,
    "nivel 2": 2,
    "nivel 3": 3,
    "nivel 4": MAX_LEVEL,
}

_SENAMHI_RIVER_COLORS: dict[str, int] = {
    "amarillo": UNKNOWN_LEVEL,  # 2
    "naranja": 3,
    "rojo": MAX_LEVEL,
}

_NWS_SEVERITIES: dict[str, int] = {
    "minor": 1,
    "moderate": UNKNOWN_LEVEL,  # 2
    "severe": 3,
    "extreme": MAX_LEVEL,
    "unknown": UNKNOWN_LEVEL,
}


def _normalize(value: object) -> str | None:
    """Return ``value.strip().casefold()`` if value is a str, else None.

    Text inputs are compared trimmed and case-insensitively; any non-str
    input (None, int, float, bytes, list, dict, ...) is not a candidate for
    any mapping table and normalizes to None.
    """
    if not isinstance(value, str):
        return None
    return value.strip().casefold()


def _lookup(table: dict[str, int], value: object) -> int:
    """Normalize value and look it up in table, defaulting to UNKNOWN_LEVEL."""
    normalized = _normalize(value)
    if normalized is None:
        return UNKNOWN_LEVEL
    return table.get(normalized, UNKNOWN_LEVEL)


def senamhi_level(nivel: object) -> int:
    """Map the SENAMHI `NIVEL` field of layers 2 (debris flows) and 5 (heavy
    rain) to a Skull Scale Level.

    "nivel 1".."nivel 4" (case/whitespace-insensitive) map to 1..4. Any other
    input, including None, numbers, or unrecognized text, maps to
    UNKNOWN_LEVEL. Never returns MIN_LEVEL: level 0 is decided only by the
    alert engine.
    """
    return _lookup(_SENAMHI_LEVELS, nivel)


def senamhi_river_level(color_text: object) -> int:
    """Map the SENAMHI layer 4 (river levels) `COLOR_TEXT` field to a Skull
    Scale Level.

    Accepts only the color text ("amarillo" -> 2, "naranja" -> 3,
    "rojo" -> 4); it must never be called with the layer's `NIVEL` field,
    which uses an unrelated numeric scale. Any other input maps to
    UNKNOWN_LEVEL, so plain numeric strings like "1" or "2" are not valid
    colors and fall back to UNKNOWN_LEVEL.
    """
    return _lookup(_SENAMHI_RIVER_COLORS, color_text)


def nws_level(severity: object) -> int:
    """Map the NWS `severity` field to a Skull Scale Level.

    "minor" -> 1, "moderate" -> 2, "severe" -> 3, "extreme" -> 4,
    "unknown" -> UNKNOWN_LEVEL (2). Any other input also maps to
    UNKNOWN_LEVEL. Never returns MIN_LEVEL.
    """
    return _lookup(_NWS_SEVERITIES, severity)


def _as_integral(value: object) -> int | None:
    """Return the int value of value if it is an Integral_Number, else None.

    An Integral_Number is either a plain int (bool excluded, since bool is a
    subclass of int in Python) or a finite float whose value.is_integer() is
    True. math.isfinite() guards nan/inf before calling int(), because
    int(float('inf')) raises OverflowError and int(float('nan')) raises
    ValueError.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _lookup_strict(table: dict[str, int], value: object) -> int | None:
    """Like ``_lookup`` but returns None for unknown/malformed input.

    The tolerant mappers above deliberately turn unknown input into
    UNKNOWN_LEVEL so the risk is never lowered. Providers that must tell
    "the source gave an unreadable value" apart from "the source confirmed a
    Caution level" call the strict variants and report the former as a data
    quality problem instead of inventing an alert.
    """
    normalized = _normalize(value)
    if normalized is None:
        return None
    return table.get(normalized)


def senamhi_level_strict(nivel: object) -> int | None:
    """``senamhi_level`` for layers 2 and 5, but None when NIVEL is not "Nivel 1".."Nivel 4"."""
    return _lookup_strict(_SENAMHI_LEVELS, nivel)


def senamhi_river_level_strict(color_text: object) -> int | None:
    """``senamhi_river_level``, but None when COLOR_TEXT is not AMARILLO/NARANJA/ROJO."""
    return _lookup_strict(_SENAMHI_RIVER_COLORS, color_text)


def cap_estimated(level: object) -> int:
    """Clamp an estimated alert's Level to MAX_ESTIMATED_LEVEL.

    Accepts an Integral_Number (an int, or a whole-number float such as
    3.0 or 4.0) and returns max(MIN_LEVEL, min(MAX_ESTIMATED_LEVEL, n)) as a
    plain int. A whole-number float is treated exactly like its int
    counterpart so that a provider passing 3.0 is never penalized relative
    to one passing 3. Any other input (None, bool, str, bytes, list, dict, a
    non-whole float such as 2.5, nan, inf or -inf) returns UNKNOWN_LEVEL.
    The return value is always a pure int, never a float or bool.
    """
    n = _as_integral(level)
    if n is None:
        return UNKNOWN_LEVEL
    return max(MIN_LEVEL, min(MAX_ESTIMATED_LEVEL, n))

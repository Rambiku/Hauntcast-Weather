# Design Document — M4: Risk Scale

## Overview

This design covers `services/risk_scale.py`, the single module where every source-specific hazard
level is converted to the 0–4 Skull Scale defined in `.kiro/steering/hazards.md`. The module is a
pure, dependency-free piece of business logic: no Django, no Supabase, no HTTP client, no I/O. It is
split out of the rest of M4 so it can ship as a small, independent pull request that the M3a
providers (NWS, Open-Meteo, USGS) can depend on immediately.

The module exposes four public functions and four public constants:

- `senamhi_level(nivel)` — maps SENAMHI layers 2 and 5 `NIVEL` text.
- `senamhi_river_level(color_text)` — maps SENAMHI layer 4 `COLOR_TEXT`.
- `nws_level(severity)` — maps NWS `severity` text.
- `cap_estimated(level)` — clamps an estimated alert's level to `MAX_ESTIMATED_LEVEL`.
- `MIN_LEVEL`, `MAX_LEVEL`, `UNKNOWN_LEVEL`, `MAX_ESTIMATED_LEVEL`.

Every function is total: it accepts any Python object and always returns a plain `int` in
`[MIN_LEVEL, MAX_LEVEL]` without raising. Unknown or malformed input never lowers the risk — it maps
to `UNKNOWN_LEVEL` (2), per the "never fake calm" and "unknown never lowers risk" invariants in
`hazards.md`.

`services/__init__.py` does NOT exist in the repository (the `services/` folder currently holds only
`alert_engine.py` and `notification_service.py`). This spec creates it as an empty file that marks the
package, as required by Requirement 8.9.

## Architecture

A single flow underlies all three text-mapping functions: normalize the raw value, look it up in a
module-level table, and fall back to `UNKNOWN_LEVEL` on any miss. `cap_estimated` instead checks
whether its input is an *Integral_Number* (an `int` that is not a `bool`, or a finite whole-number
`float`) and clamps it.

```mermaid
flowchart LR
    A[Raw source value] --> B{str?}
    B -- no --> U[UNKNOWN_LEVEL]
    B -- yes --> C["_normalize: strip + casefold"]
    C --> D{"match in table\n(_SENAMHI_LEVELS /\n_SENAMHI_RIVER_COLORS /\n_NWS_SEVERITIES)"}
    D -- hit --> L[Level from table]
    D -- miss --> U

    E[cap_estimated input] --> F{"int, not bool?"}
    F -- yes --> H[use as-is]
    F -- no --> G{"finite float,\nis_integer()?"}
    G -- yes --> H2[int(value)]
    G -- no --> U
    H --> I["clamp to [MIN_LEVEL, MAX_ESTIMATED_LEVEL]"]
    H2 --> I
```

No new Django app, endpoint, or database access is involved. The file lives at
`services/risk_scale.py` per `structure.md` ("Level conversions → only in `services/risk_scale.py`").

### Module layout

```
services/
  __init__.py     — new, empty package marker
  risk_scale.py   — constants, _normalize, _lookup, senamhi_level,
                     senamhi_river_level, nws_level, cap_estimated
tests/
  test_m4_risk_scale.py — example tests + Hypothesis properties
```

## Components and Interfaces

### `services/risk_scale.py`

```python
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
# once their respective provider exists (see requirements.md Requirement 7).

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

    Centralizes the tolerant-comparison rule from requirements.md: text
    inputs are compared trimmed and case-insensitively; any non-str input
    (None, int, float, bytes, list, dict, ...) is not a candidate for any
    mapping table and normalizes to None.
    """
    if not isinstance(value, str):
        return None
    return value.strip().casefold()


def _lookup(table: dict[str, int], value: object) -> int:
    """Normalize value and look it up in table, defaulting to UNKNOWN_LEVEL.

    Shared by every text-mapping function so each one only needs to supply
    its own table.
    """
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
    UNKNOWN_LEVEL, which also means plain numeric strings like "1" or "2" are
    not valid colors and correctly fall back to UNKNOWN_LEVEL instead of
    being confused with the NIVEL scale.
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


def cap_estimated(level: object) -> int:
    """Clamp an estimated alert's Level to MAX_ESTIMATED_LEVEL.

    Accepts an Integral_Number (an int, or a whole-number float such as
    3.0 or 4.0) and returns max(MIN_LEVEL, min(MAX_ESTIMATED_LEVEL, n)) as a
    plain int. A whole-number float is treated exactly like its int
    counterpart so that a provider passing 3.0 is never penalized relative
    to one passing 3 (an unknown/non-integral value must never *lower* the
    risk). Any other input — None, bool, str, bytes, list, dict, a
    non-whole float such as 2.5, nan, inf or -inf — returns UNKNOWN_LEVEL.
    The return value is always a pure int, never a float or bool.
    """
    n = _as_integral(level)
    if n is None:
        return UNKNOWN_LEVEL
    return max(MIN_LEVEL, min(MAX_ESTIMATED_LEVEL, n))
```

**Design decisions:**

- `_normalize` and `_lookup` are private helpers shared by all three text-mapping functions, so each
  mapping table is the only thing that needs to change when tuning or extending a mapping — no
  duplicated trimming/casefolding/fallback logic.
- Table values reuse `MAX_LEVEL` / `UNKNOWN_LEVEL` where the numeric value coincides (e.g. `"nivel 4"`
  and `MAX_LEVEL` are both 4) instead of repeating the literal, per Requirement 1.5.
- `cap_estimated` rejects `bool` explicitly before the `int` check, because `isinstance(True, int)` is
  `True` in Python and would otherwise silently accept `True`/`False` as `1`/`0`.
- `math.isfinite` is checked before `int(value)` for floats so `nan`/`inf`/`-inf` never raise; they
  simply fail the Integral_Number test and fall through to `UNKNOWN_LEVEL`.
- Extending the module for a new source (e.g. GDACS) means adding one more private table and one more
  public function that calls `_lookup`, with no change to existing functions — satisfying Requirement
  7.3.

## Data Models

No new data model is introduced. The module operates purely on primitive Python values (the raw
`object` passed in, and the `int` Level returned). It reads and produces values compatible with the
existing `HazardAlert.level` field in `integrations/weather_providers/base.py`.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a
system — essentially, a formal statement about what the system should do. Properties serve as the
bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Totality and range

For all inputs of any type (str, None, int, float, bool, bytes, list, dict, or any other object),
calling `senamhi_level`, `senamhi_river_level`, `nws_level` or `cap_estimated` SHALL NOT raise, and
SHALL return a value `x` such that `type(x) is int` (never `bool`, never `float`) and
`MIN_LEVEL <= x <= MAX_LEVEL`.

**Validates: Requirements 2.6, 3.6, 4.7, 6.1, 6.2, 6.3**

### Property 2: Unknown input never lowers the risk

For all inputs to `senamhi_level`, `senamhi_river_level` or `nws_level` whose normalized form (per
`_normalize`) does not appear as a key in that function's mapping table, the function SHALL return
exactly `UNKNOWN_LEVEL`.

To generate "not a Known_Value" inputs with Hypothesis: draw from
`st.one_of(st.text(), st.none(), st.integers(), st.floats(), st.binary(), st.lists(st.text()), st.dictionaries(st.text(), st.text()))`
and, for text inputs, filter with `assume(_normalize(x) not in table)` (where `table` is the relevant
private table for the function under test) so generated strings that happen to coincide with a real
key are excluded; non-str inputs never match any table and need no filtering.

**Validates: Requirements 2.5, 3.1, 3.5, 4.6, 6.4**

### Property 3: Format tolerance

For all Known_Values `k` of a given mapping table and for all strings obtained by changing the
letter case of `k` and/or adding leading or trailing whitespace, the corresponding function SHALL
return the same Level as it returns for `k` itself.

**Validates: Requirements 6.5**

### Property 4: `cap_estimated` is bounded, idempotent, monotonic, and float/int-consistent

For all Integral_Numbers `x` and `y` (ints, excluding bool, or finite whole-number floats):

- `cap_estimated(x) <= MAX_ESTIMATED_LEVEL` (bounded).
- `cap_estimated(cap_estimated(x)) == cap_estimated(x)` (idempotence).
- if `x <= y` then `cap_estimated(x) <= cap_estimated(y)` (monotonicity).
- if `x` is a whole-number float, `cap_estimated(x) == cap_estimated(int(x))` (float/int consistency).

**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.7**

### Property 5: Monotonic mapping tables

For all pairs of Known_Values of `nws_level` other than `"unknown"`, taken in the order minor,
moderate, severe, extreme, the earlier label SHALL map to a Level less than or equal to the Level of
a later label. For all pairs of Known_Values of `senamhi_level`, taken in the order "nivel 1" through
"nivel 4", the same ordering property SHALL hold.

**Validates: Requirements 7.1, 7.2**

### Property 6: Floor guarantees per function

For all inputs, `senamhi_level` and `nws_level` SHALL NOT return `MIN_LEVEL` (0), and
`senamhi_river_level` SHALL NOT return a value less than 2.

**Validates: Requirements 6.6**

## Error Handling

The module has no error-handling branches in the exceptional sense — every function is total and
returns a sentinel (`UNKNOWN_LEVEL`) instead of raising. The table below enumerates representative
inputs and their resulting Level, which doubles as the example-based test matrix:

| Input | `senamhi_level` | `senamhi_river_level` | `nws_level` | `cap_estimated` |
|---|---|---|---|---|
| `None` | 2 | 2 | 2 | 2 |
| `True` (bool) | 2 | 2 | 2 | 2 |
| `b"nivel 1"` (bytes) | 2 | 2 | 2 | 2 |
| `""` (empty string) | 2 | 2 | 2 | 2 (not an Integral_Number) |
| `"Nivel 5"` | 2 (not in table) | — | — | — |
| `"NIVEL 3 "` (case/whitespace) | 3 | — | — | — |
| `"1"` | — | 2 (not a color) | — | — |
| `"2"` | — | 2 (not a color) | — | — |
| `"Nivel 2"` | — | 2 (not a color) | — | — |
| `"AMARILLO"` | — | 2 | — | — |
| `3` (int) | — | — | — | 3 |
| `3.0` (float) | — | — | — | 3 |
| `4.0` (float) | — | — | — | 3 (clamped) |
| `2.5` (non-integral float) | — | — | — | 2 (UNKNOWN_LEVEL) |
| `float("nan")` | — | — | — | 2 |
| `float("inf")` | — | — | — | 2 |
| `float("-inf")` | — | — | — | 2 |
| `[]` (list) | 2 | 2 | 2 | 2 |
| `{}` (dict) | 2 | 2 | 2 | 2 |
| arbitrary object instance | 2 | 2 | 2 | 2 |

## Testing Strategy

Tests live in `tests/test_m4_risk_scale.py`, use `pytest` + `Hypothesis`, use type hints and
`from __future__ import annotations`, and perform no network calls and no Supabase access (per
`tech.md` and Requirement 8.7).

**Unit tests (examples and edge cases):**

- One example test per Known_Value of `_SENAMHI_LEVELS`, `_SENAMHI_RIVER_COLORS` and
  `_NWS_SEVERITIES`, asserting the exact mapped Level (Requirement 8.1).
- `senamhi_river_level("1")`, `senamhi_river_level("2")`, `senamhi_river_level("Nivel 2")` all equal
  `UNKNOWN_LEVEL` (Requirement 8.5).
- `cap_estimated(3.0) == 3`, `cap_estimated(4.0) == 3`, `cap_estimated(2.5) == UNKNOWN_LEVEL`,
  `cap_estimated(True) == UNKNOWN_LEVEL`, each asserted together with `type(result) is int`
  (Requirements 5.6, 5.7, 6.2, 6.3, 8.10).

**Property-based tests (Hypothesis, ≥100 examples each via `@settings(max_examples=100)` or higher):**

```python
# Feature: m4-risk-scale, Property 1: totality and range
@settings(max_examples=100)
@given(value=st.one_of(st.text(), st.none(), st.integers(), st.floats(),
                        st.booleans(), st.binary(),
                        st.lists(st.text()), st.dictionaries(st.text(), st.text())))
def test_property_1_totality_and_range(value):
    for fn in (senamhi_level, senamhi_river_level, nws_level, cap_estimated):
        result = fn(value)
        assert type(result) is int
        assert MIN_LEVEL <= result <= MAX_LEVEL
```

```python
# Feature: m4-risk-scale, Property 2: unknown input never lowers the risk
@settings(max_examples=100)
@given(value=st.one_of(st.text(), st.none(), st.integers(), st.floats(),
                        st.binary(), st.lists(st.text()),
                        st.dictionaries(st.text(), st.text())))
def test_property_2_unknown_never_lowers_risk(value):
    assume(_normalize(value) not in _SENAMHI_LEVELS)
    assert senamhi_level(value) == UNKNOWN_LEVEL
    # repeat the assume/assert pair for senamhi_river_level and nws_level
    # against their own tables
```

```python
# Feature: m4-risk-scale, Property 3: format tolerance
@settings(max_examples=100)
@given(key=st.sampled_from(sorted(_NWS_SEVERITIES)),
       pad_left=st.text(alphabet=" \t", max_size=3),
       pad_right=st.text(alphabet=" \t", max_size=3))
def test_property_3_format_tolerance(key, pad_left, pad_right):
    variant = pad_left + key.upper() + pad_right
    assert nws_level(variant) == nws_level(key)
    # repeat for senamhi_level / _SENAMHI_LEVELS and
    # senamhi_river_level / _SENAMHI_RIVER_COLORS
```

```python
# Feature: m4-risk-scale, Property 4: cap_estimated bounded, idempotent, monotonic, float/int-consistent
@settings(max_examples=100)
@given(x=st.integers(min_value=-1000, max_value=1000),
       y=st.integers(min_value=-1000, max_value=1000))
def test_property_4_cap_estimated(x, y):
    cx, cy = cap_estimated(x), cap_estimated(y)
    assert cx <= MAX_ESTIMATED_LEVEL
    assert cap_estimated(cx) == cx
    if x <= y:
        assert cx <= cy
    assert cap_estimated(float(x)) == cx
```

```python
# Feature: m4-risk-scale, Property 5: monotonic mapping tables
def test_property_5_monotonic_nws_order():
    order = ["minor", "moderate", "severe", "extreme"]
    levels = [nws_level(label) for label in order]
    assert levels == sorted(levels)

def test_property_5_monotonic_senamhi_order():
    order = ["nivel 1", "nivel 2", "nivel 3", "nivel 4"]
    levels = [senamhi_level(label) for label in order]
    assert levels == sorted(levels)
```

```python
# Feature: m4-risk-scale, Property 6: floor guarantees per function
@settings(max_examples=100)
@given(value=st.one_of(st.text(), st.none(), st.integers(), st.floats(), st.binary()))
def test_property_6_floor_guarantees(value):
    assert senamhi_level(value) != MIN_LEVEL
    assert nws_level(value) != MIN_LEVEL
    assert senamhi_river_level(value) >= 2
```

Property 5 is a small, fixed-order check (four or two labels) rather than a randomized generator —
Hypothesis adds no value when the full input space is four known labels, so a plain assertion over
the fixed list is sufficient and still satisfies Requirement 7's intent.

## Integration

This module has no consumers implemented in this spec; it is called by providers added in M3a/M3b
and by the M4 alert engine. Representative future usage, for illustration only:

- The NWS provider, after parsing a feature's `properties`, would compute
  `level = nws_level(props.get("severity"))` and set that on the `HazardAlert.level` field, with
  `kind="official"`.
- The SENAMHI layer-4 (river) provider would read `COLOR_TEXT` and compute
  `level = senamhi_river_level(feature["attributes"].get("COLOR_TEXT"))`, never the layer's `NIVEL`
  field, per Requirement 3.1.
- An estimated provider (e.g. Open-Meteo-based heat-wave detection) would compute a raw threshold
  level internally and then call `level = cap_estimated(computed_level)` before building the
  `HazardAlert`, with `kind="estimated"`, guaranteeing it never reaches `MAX_LEVEL` (4).

No provider is implemented as part of this spec; `services/alert_engine.py` and all
`integrations/weather_providers/*.py` modules other than `base.py` remain out of scope, per the
"Out of scope" section of requirements.md.

# Requirements Document

## Introduction

This spec covers the first piece of module M4: `services/risk_scale.py`, the single place where
source-specific hazard levels are converted to the 0–4 Skull Scale. It is split from the rest of M4 on
purpose. The M3a providers (Open-Meteo, NWS, USGS) call these functions, so the file must ship as a small,
independent pull request before the alert engine exists.

The module consists of pure functions and constants. It performs no I/O and has no dependency on Django,
Supabase or the network. Per `tech.md` and `structure.md`, level conversions live only in this file;
providers call it and never invent their own scale.

Consumers: the M3a providers (NWS, Open-Meteo, USGS), the M3b providers (SENAMHI, SMN) and the M4 alert engine.

### Out of scope

- `services/alert_engine.py`: choosing providers, deduplicating, computing the overall level and
  `sources_status`. These belong to the rest of M4.
- Estimated-risk thresholds (how much rain, wind or heat yields each level). The M3 spec defines them.
- Any provider, endpoint, repository, or change to `docs/api-contract.md`.
- Mappings for GDACS, USGS (magnitude to level) and other sources. They are added when their provider exists
  (see Requirement 7).

### Design decisions recorded here

- Text comparison is tolerant: input is trimmed of leading and trailing whitespace and compared case-insensitively
  (`strip()` and `casefold()`), because SENAMHI and NWS may vary capitalization and spacing.
- Level 0 is never returned by the source mappers. Level 0 means "no alerts and every source answered", which
  only the alert engine can decide.

## Glossary

- **Risk_Scale**: the module `services/risk_scale.py`.
- **Skull_Scale**: the 0–4 integer scale defined in `.kiro/steering/hazards.md` (0 Calm, 1 Watchful, 2 Caution,
  3 Danger, 4 Extreme).
- **Level**: an `int` on the Skull_Scale.
- **MIN_LEVEL**: the constant 0, the lowest Level.
- **MAX_LEVEL**: the constant 4, the highest Level.
- **UNKNOWN_LEVEL**: the constant 2, the Level assigned to unknown or malformed input.
- **MAX_ESTIMATED_LEVEL**: the constant 3, the highest Level an estimated alert may have.
- **Known_Value**: an input that, after normalization, appears in the mapping table of the relevant function.
- **Normalized_Text**: a `str` input after `strip()` and `casefold()`.
- **Unknown_Input**: any input that is not a Known_Value, including `None`, non-`str` types, empty strings and
  unrecognized text.
- **Integral_Number**: an input that is either an `int` that is not a `bool`, or a finite `float` whose value is a
  whole number (for example `3.0`, `4.0` or `-1.0`). Its **Integral_Value** is the corresponding `int` (`3.0` has
  the Integral_Value 3).
- **senamhi_level**: the function that maps the SENAMHI `NIVEL` field of layers 2 (debris flows) and 5 (heavy rain).
- **senamhi_river_level**: the function that maps the SENAMHI `COLOR_TEXT` field of layer 4 (river levels).
- **nws_level**: the function that maps the NWS `severity` field.
- **cap_estimated**: the function that limits a Level for an estimated alert.
- **Official_Alert**: an alert with `kind` equal to `"official"`.
- **Estimated_Alert**: an alert with `kind` equal to `"estimated"`.

---

## Requirements

### Requirement 1: Level constants

**User Story:** As a provider author, I want named constants for the scale limits and the default level, so that
no magic numbers are scattered through the code.

#### Acceptance Criteria

1. THE Risk_Scale SHALL define MIN_LEVEL with the value 0.
2. THE Risk_Scale SHALL define MAX_LEVEL with the value 4.
3. THE Risk_Scale SHALL define UNKNOWN_LEVEL with the value 2.
4. THE Risk_Scale SHALL define MAX_ESTIMATED_LEVEL with the value 3.
5. THE Risk_Scale SHALL use these constants, and no repeated numeric literals, in every mapping function.

### Requirement 2: SENAMHI level mapping for layers 2 and 5

**User Story:** As the SENAMHI provider, I want to convert the `NIVEL` text of the debris-flow and heavy-rain
layers to a Level, so that official SENAMHI alerts appear on the Skull_Scale.

#### Acceptance Criteria

1. WHEN senamhi_level receives a Normalized_Text equal to `"nivel 1"`, THE Risk_Scale SHALL return 1.
2. WHEN senamhi_level receives a Normalized_Text equal to `"nivel 2"`, THE Risk_Scale SHALL return 2.
3. WHEN senamhi_level receives a Normalized_Text equal to `"nivel 3"`, THE Risk_Scale SHALL return 3.
4. WHEN senamhi_level receives a Normalized_Text equal to `"nivel 4"`, THE Risk_Scale SHALL return 4.
5. IF senamhi_level receives an Unknown_Input, THEN THE Risk_Scale SHALL return UNKNOWN_LEVEL.
6. THE senamhi_level function SHALL return a Level between 1 and MAX_LEVEL inclusive for every input.

### Requirement 3: SENAMHI river level mapping for layer 4

**User Story:** As the SENAMHI provider, I want to convert the river-level color to a Level, so that river alerts
are not distorted by the different numeric scale of layer 4.

#### Acceptance Criteria

1. THE senamhi_river_level function SHALL accept only the `COLOR_TEXT` value as input and SHALL NOT accept or
   use the `NIVEL` value of layer 4.
2. WHEN senamhi_river_level receives a Normalized_Text equal to `"amarillo"`, THE Risk_Scale SHALL return 2.
3. WHEN senamhi_river_level receives a Normalized_Text equal to `"naranja"`, THE Risk_Scale SHALL return 3.
4. WHEN senamhi_river_level receives a Normalized_Text equal to `"rojo"`, THE Risk_Scale SHALL return 4.
5. IF senamhi_river_level receives an Unknown_Input, THEN THE Risk_Scale SHALL return UNKNOWN_LEVEL.
6. THE senamhi_river_level function SHALL return a Level between 2 and MAX_LEVEL inclusive for every input.

### Requirement 4: NWS severity mapping

**User Story:** As the NWS provider, I want to convert the `severity` text to a Level, so that official US alerts
appear on the Skull_Scale.

#### Acceptance Criteria

1. WHEN nws_level receives a Normalized_Text equal to `"minor"`, THE Risk_Scale SHALL return 1.
2. WHEN nws_level receives a Normalized_Text equal to `"moderate"`, THE Risk_Scale SHALL return 2.
3. WHEN nws_level receives a Normalized_Text equal to `"severe"`, THE Risk_Scale SHALL return 3.
4. WHEN nws_level receives a Normalized_Text equal to `"extreme"`, THE Risk_Scale SHALL return 4.
5. WHEN nws_level receives a Normalized_Text equal to `"unknown"`, THE Risk_Scale SHALL return UNKNOWN_LEVEL.
6. IF nws_level receives an Unknown_Input, THEN THE Risk_Scale SHALL return UNKNOWN_LEVEL.
7. THE nws_level function SHALL return a Level between 1 and MAX_LEVEL inclusive for every input.

### Requirement 5: Estimated-alert cap

**User Story:** As a provider author, I want estimated alerts limited to level 3, so that level 4 stays reserved
for Official_Alerts.

#### Acceptance Criteria

1. WHEN cap_estimated receives an Integral_Number whose Integral_Value is less than or equal to
   MAX_ESTIMATED_LEVEL, THE Risk_Scale SHALL return that Integral_Value as an `int`, clamped below to MIN_LEVEL.
2. WHEN cap_estimated receives an Integral_Number whose Integral_Value is greater than MAX_ESTIMATED_LEVEL, THE
   Risk_Scale SHALL return MAX_ESTIMATED_LEVEL.
3. FOR ALL Integral_Numbers x, THE cap_estimated function SHALL return a value less than or equal to
   MAX_ESTIMATED_LEVEL.
4. FOR ALL Integral_Numbers x, cap_estimated applied to the result of cap_estimated of x SHALL return the same
   value as cap_estimated of x (idempotence).
5. FOR ALL Integral_Numbers x and y with x less than or equal to y, cap_estimated of x SHALL be less than or equal
   to cap_estimated of y (monotonicity).
6. IF cap_estimated receives an Unknown_Input that is not an Integral_Number, including `None`, `bool`, `str`,
   `bytes`, `list`, `dict`, a `float` that is not a whole number (for example `2.5`), `nan`, `inf` and `-inf`,
   THEN THE Risk_Scale SHALL return UNKNOWN_LEVEL.
7. FOR ALL whole-number floats f, cap_estimated of f SHALL return the same value as cap_estimated of the `int`
   Integral_Value of f, so that a provider passing `3.0` never receives a lower Level than a provider passing `3`.

### Requirement 6: Safe handling of unknown and malformed input

**User Story:** As the alert engine, I want every mapping function to be total and conservative, so that bad
source data never lowers the risk and never crashes a provider.

#### Acceptance Criteria

1. FOR ALL inputs of any type, including `str`, `None`, `int`, `float`, `bytes`, `list` and `dict`, each public
   mapping function SHALL return without raising an exception.
2. FOR ALL inputs of any type, each public mapping function SHALL return a value whose type is exactly `int`
   and whose value is between MIN_LEVEL and MAX_LEVEL inclusive. This includes cap_estimated, which SHALL return a
   pure `int` and never a `float`, even when its input is a `float`.
3. THE Risk_Scale SHALL NOT return a `bool` from any public mapping function.
4. FOR ALL inputs that are not Known_Values of senamhi_level, senamhi_river_level or nws_level respectively, the
   corresponding function SHALL return UNKNOWN_LEVEL.
5. WHEN a `str` input differs from a Known_Value only by letter case or by leading or trailing whitespace, THE
   Risk_Scale SHALL return the Level of that Known_Value.
6. THE senamhi_level and nws_level functions SHALL NOT return MIN_LEVEL for any input, because the alert engine
   alone decides when a place is at level 0.

### Requirement 7: Monotonic mappings and extensibility

**User Story:** As a maintainer, I want the mappings to be ordered and easy to extend, so that new sources can be
added without changing existing behavior.

#### Acceptance Criteria

1. FOR ALL pairs of Known_Values of nws_level other than `"unknown"`, a more severe label SHALL map to a Level
   greater than or equal to the Level of a less severe label, in the order minor, moderate, severe, extreme.
2. FOR ALL pairs of Known_Values of senamhi_level, a higher level number SHALL map to a Level greater than or
   equal to the Level of a lower level number.
3. WHERE a new data source is added, THE Risk_Scale SHALL receive a new public function in the same file that
   follows the same rules of tolerant comparison, UNKNOWN_LEVEL for unknown input, and no exceptions.
4. THE Risk_Scale SHALL NOT import Django, Supabase, any HTTP client or any module that performs I/O.

### Requirement 8: Verification by tests

**User Story:** As a reviewer, I want automated tests for the scale, so that the invariants in `hazards.md`
are checked on every change.

#### Acceptance Criteria

1. THE test suite in `tests/test_m4_risk_scale.py` SHALL include example-based tests that assert every Known_Value
   maps exactly to the table in Requirements 2, 3 and 4.
2. THE test suite SHALL include a Hypothesis property that, for inputs drawn from `st.one_of` of text, none,
   integers, floats, binary and lists, asserts that each public function returns an `int` in the range 0 to 4
   without raising.
3. THE test suite SHALL include a Hypothesis property that, for generated inputs that are not Known_Values,
   asserts the result is exactly UNKNOWN_LEVEL.
4. THE test suite SHALL include Hypothesis properties asserting that cap_estimated is bounded by 3, idempotent
   and monotonic over integers and over whole-number floats, and that a whole-number float gives the same result
   as its Integral_Value.
5. THE test suite SHALL include example-based tests asserting that `senamhi_river_level` maps by color and
   returns UNKNOWN_LEVEL for the strings `"1"`, `"2"` and `"Nivel 2"`.
6. WHERE optional monotonicity properties are included, THE test suite SHALL assert the orderings of
   Requirement 7.
7. THE test suite SHALL NOT perform network calls or read from Supabase.
8. THE Risk_Scale and its tests SHALL use Python type hints and `from __future__ import annotations`.
9. IF `services/__init__.py` does not exist, THEN THE change SHALL create it as an empty package marker.
10. THE test suite SHALL include example-based tests asserting that cap_estimated returns 3 for `3.0`, 3 for `4.0`
    and UNKNOWN_LEVEL for `2.5`, and that each result has the exact type `int`.

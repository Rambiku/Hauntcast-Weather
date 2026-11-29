# Implementation Plan: M4 · Risk Scale (`services/risk_scale.py`)

## Overview

Implement the first, independent piece of M4: `services/risk_scale.py`, the single place where
source-specific levels are converted to the 0–4 Skull Scale. The module is made of pure functions and
constants, with no I/O, no Django, no Supabase and no network. It ships as a small pull request so the
M3a providers can depend on it before the alert engine exists.

The code in task 2 is the exact code from the design document. Nothing is added outside the design.
`services/__init__.py` does not exist yet, so task 1 creates it as an empty file.

## Tasks

- [x] 1. Create the `services` package marker
  - Create `services/__init__.py` as an empty file
  - Do not modify `services/alert_engine.py` or `services/notification_service.py`
  - _Requirements: 8.9_

- [x] 2. Create `services/risk_scale.py` with the exact code from the design
  - Start the file with `from __future__ import annotations` and `import math`
  - Define `__all__` and the constants `MIN_LEVEL = 0`, `MAX_LEVEL = 4`, `UNKNOWN_LEVEL = 2`, `MAX_ESTIMATED_LEVEL = 3`
  - Define the private tables `_SENAMHI_LEVELS`, `_SENAMHI_RIVER_COLORS` and `_NWS_SEVERITIES`, reusing `MAX_LEVEL` and `UNKNOWN_LEVEL` where the values coincide
  - Define `_normalize` (`strip()` + `casefold()` for `str`, else `None`) and `_lookup` (falls back to `UNKNOWN_LEVEL`)
  - Define the public functions `senamhi_level`, `senamhi_river_level` and `nws_level`, each calling `_lookup` with its own table
  - Define `_as_integral` (rejects `bool`, accepts `int`, accepts finite whole-number `float`) and `cap_estimated` (clamps to `[MIN_LEVEL, MAX_ESTIMATED_LEVEL]`, returns `UNKNOWN_LEVEL` for non-integral input)
  - Use type hints and docstrings as written in the design; import nothing that performs I/O (no Django, Supabase or HTTP client)
  - Add nothing that is not in the design document
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 5.1, 5.2, 5.6, 5.7, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 7.3, 7.4, 8.8_

- [x] 3. Checkpoint - Verify the module imports and Django still starts
  - Run `python -c "from services.risk_scale import *"` and confirm it prints no error
  - Run `python manage.py check` and confirm 0 errors
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Create `tests/test_m4_risk_scale.py`
  - [x] 4.1 Write example-based tests for the three text mappings
    - Create the file with `from __future__ import annotations`, type hints, and imports from `services.risk_scale`
    - One assertion per Known_Value of `_SENAMHI_LEVELS`, `_SENAMHI_RIVER_COLORS` and `_NWS_SEVERITIES`, checking the exact Level (use `pytest.mark.parametrize`)
    - Assert `senamhi_river_level("1")`, `senamhi_river_level("2")` and `senamhi_river_level("Nivel 2")` all return `UNKNOWN_LEVEL`
    - No network calls and no Supabase access
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.2, 3.3, 3.4, 4.1, 4.2, 4.3, 4.4, 4.5, 8.1, 8.5, 8.7, 8.8_

  - [x] 4.2 Write example-based tests for `cap_estimated`
    - Assert results for `3`, `4`, `-1`, `3.0`, `4.0`, `2.5`, `True`, `None`, `float("nan")`, `float("inf")` and `float("-inf")` (expected: 3, 3, 0, 3, 3, 2, 2, 2, 2, 2, 2)
    - Assert `type(result) is int` for every case, so a `float` or `bool` is never returned
    - _Requirements: 5.1, 5.2, 5.6, 5.7, 6.2, 6.3, 8.10_

  - [x]* 4.3 Write property tests for totality and unknown input (Properties 1 and 2)
    - **Property 1: Totality and range**
    - **Property 2: Unknown input never lowers the risk**
    - Label each test with `# Feature: m4-risk-scale, Property N: ...` and use `@settings(max_examples=100)` at least
    - Property 1: inputs from `st.one_of` of text, none, integers, floats, booleans, binary, lists and dictionaries; every public function returns exactly `int` within 0 to 4 without raising
    - Property 2: for inputs whose `_normalize` result is not in the function's own table, `senamhi_level`, `senamhi_river_level` and `nws_level` return exactly `UNKNOWN_LEVEL` (use `assume`)
    - **Validates: Requirements 2.5, 2.6, 3.1, 3.5, 3.6, 4.6, 4.7, 6.1, 6.2, 6.3, 6.4, 8.2, 8.3**

  - [x]* 4.4 Write property tests for format tolerance and `cap_estimated` (Properties 3 and 4)
    - **Property 3: Format tolerance**
    - **Property 4: `cap_estimated` is bounded, idempotent, monotonic and float/int-consistent**
    - Label each test with `# Feature: m4-risk-scale, Property N: ...` and use `@settings(max_examples=100)` at least
    - Property 3: for each table key, changing letter case and adding leading or trailing whitespace returns the same Level as the key
    - Property 4: over integers and over whole-number floats, assert result `<= MAX_ESTIMATED_LEVEL`, idempotence, monotonicity, and `cap_estimated(float(x)) == cap_estimated(x)`
    - **Validates: Requirements 5.3, 5.4, 5.5, 5.7, 6.5, 8.4**

  - [x]* 4.5 Write property tests for monotonic tables and floors (Properties 5 and 6)
    - **Property 5: Monotonic mapping tables**
    - **Property 6: Floor guarantees per function**
    - Label each test with `# Feature: m4-risk-scale, Property N: ...`; the Hypothesis test of Property 6 uses `@settings(max_examples=100)` at least
    - Property 5: `nws_level` over minor, moderate, severe, extreme and `senamhi_level` over "nivel 1" to "nivel 4" are non-decreasing (plain assertion over the fixed order)
    - Property 6: `senamhi_level` and `nws_level` never return `MIN_LEVEL`, and `senamhi_river_level` never returns less than 2, for any input
    - **Validates: Requirements 3.6, 6.6, 7.1, 7.2, 8.6**

- [x] 5. Final checkpoint - Full test suite green
  - Run `python -m pytest tests/test_m4_risk_scale.py -v`
  - Run `python -m pytest tests/ -q` and confirm the whole suite passes
  - If a Hypothesis property finds a bug, note it for the log in task 6
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Add a dated entry to `docs/bitacora-kiro.md`
  - Read the file first and append to the end; do not overwrite existing entries
  - Write the entry in Spanish with the date of the work, under a heading for the spec `m4-risk-scale`
  - State that the spec was split from the rest of M4 to unblock the M3a providers
  - State that the design review caught an error: the design claimed `services/__init__.py` existed, and it did not
  - If any Hypothesis property found a bug during implementation, record it; otherwise say none was found
  - _Requirements: 8.9_

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP; tasks 1, 2, 3, 4.1, 4.2, 5 and 6 are required.
- Each task references specific requirements from `requirements.md` for traceability.
- On Windows, run `python` (not `python3`) for all commands.
- Tests use no network and no Supabase; `services/risk_scale.py` imports no Django, Supabase or HTTP client.
- Do not run `git commit` or `git push`; suggested commit message: `feat: add Skull Scale risk mapping module`. Suggested branch: `m4/risk-scale`.
- Tasks 4.1 to 4.5 all write to `tests/test_m4_risk_scale.py`, so they run in separate waves.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4.1"] },
    { "id": 4, "tasks": ["4.2"] },
    { "id": 5, "tasks": ["4.3"] },
    { "id": 6, "tasks": ["4.4"] },
    { "id": 7, "tasks": ["4.5"] },
    { "id": 8, "tasks": ["5"] },
    { "id": 9, "tasks": ["6"] }
  ]
}
```

# integrations/weather_providers/base.py
from __future__ import annotations

import dataclasses
from typing import Protocol


@dataclasses.dataclass
class HazardAlert:
    """One normalized hazard alert returned by any weather provider.

    ``level`` is an integer on the Skull Scale (0 = Calm, 4 = Extreme).
    ``kind`` is either "official" (issued by a national weather service)
    or "estimated" (computed from forecast data with thresholds).
    ``hazard`` must be one of the 23 slugs defined in .kiro/steering/hazards.md.

    Time fields (all UTC ISO 8601, ``YYYY-MM-DDTHH:MM:SSZ``) and what they mean:

    - ``starts_at`` / ``ends_at``: the period the *source* says the phenomenon is
      expected or in force. ``None`` means "the source does not state it": it is
      never filled with the time of the query or with an assumed duration.
    - ``issued_at``: when the source says the advisory was issued/published.
      ``issued_precision`` is ``"date"`` when the source only gives a calendar
      date (the time of day is then not meaningful) or ``"datetime"``.
    - ``peak_starts_at`` / ``peak_ends_at``: interval of greatest intensity,
      only for estimated alerts derived from an hourly series. ``None`` when
      the source data cannot tell (for example a daily forecast).

    The time the *query* was made is never stored here; it is the response's
    ``updated_at``.

    Likelihood and location fields:

    - ``probability_percent`` (0-100) is set only when the source supplies a
      usable probability, and ``probability_basis`` says what it is the
      probability OF (for example ``"precipitation"``: chance of any
      precipitation, not of the forecast intensity). It is never derived from
      ``level`` or from ``kind``.
    - ``intensity`` ("moderate" | "high" | "extreme") describes how large the
      forecast value is for estimated alerts. It is a different dimension from
      ``level`` (the risk rating): see docs/api-contract.md.
    - ``scope`` says how the alert relates to the queried point:
      ``"point"`` (the source tested the exact point against an alert zone),
      ``"area"`` (a gridded forecast representing an area of about
      ``resolution_km``), ``"municipality"`` (nearest municipality forecast) or
      ``"regional"`` (an event or station somewhere around the point).
    - ``distance_km`` is the great-circle distance from the queried point to the
      event, station or municipality when it can be computed, else ``None``.
    """

    id: str
    hazard: str                           # one of the 23 slugs in hazards.md
    level: int                            # 0–4 Skull Scale
    kind: str                             # "official" | "estimated"
    source: str                           # e.g. "senamhi", "nws", "open_meteo"
    title: str
    description: str
    official_recommendation: str | None   # SENAMHI RECOMENDAC or NWS instruction
    area_name: str | None
    starts_at: str | None                 # UTC ISO 8601, None = not stated by the source
    ends_at: str | None                   # UTC ISO 8601, None = not stated by the source
    source_url: str | None
    # --- additions; all optional so existing constructors keep working ------
    issued_at: str | None = None
    issued_precision: str | None = None   # "date" | "datetime"
    peak_starts_at: str | None = None
    peak_ends_at: str | None = None
    probability_percent: float | None = None
    probability_basis: str | None = None
    intensity: str | None = None          # "moderate" | "high" | "extreme"
    scope: str | None = None               # "point" | "area" | "municipality" | "regional"
    resolution_km: float | None = None
    distance_km: float | None = None


@dataclasses.dataclass
class CurrentWeather:
    """Current conditions for a location, as far as the source provides them.

    Every measurement is optional: a field the source did not supply is
    ``None`` and the UI hides it. ``status`` is ``"ok"`` when at least the
    temperature is known, otherwise ``"unavailable"`` (with ``error`` set).
    A failed lookup is therefore explicit and never looks like calm weather.
    """

    status: str                            # "ok" | "unavailable"
    source: str
    observed_at: str | None = None         # UTC ISO 8601 time of the model's "current" value
    temperature_c: float | None = None
    apparent_temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    weather_code: int | None = None        # WMO code; the frontend maps it to text
    is_day: bool | None = None
    wind_speed_kmh: float | None = None
    wind_gusts_kmh: float | None = None
    temp_max_c: float | None = None        # high of the location's local day
    temp_min_c: float | None = None        # low of the location's local day
    scope: str | None = None               # "area" for gridded model data
    resolution_km: float | None = None
    grid_distance_km: float | None = None  # requested point -> model grid point
    error: str | None = None


@dataclasses.dataclass
class ProviderResult:
    """Outcome of a single provider fetch.

    When ``ok`` is True the fetch succeeded; ``alerts`` may be empty (meaning
    the source was reachable and found no active hazards for that point) and
    ``error`` is None.

    When ``ok`` is False the fetch failed or was partial, and ``error`` contains
    a human-readable description. Single-request providers return no alerts on
    failure. A provider that queries independent sources (such as SENAMHI's
    layers) or evaluates independent variables (such as Open-Meteo) may retain
    the alerts it could build while reporting what failed or was incomplete.

    The alert engine (M4) uses ``ok`` and ``error`` to populate the
    ``sources_status`` array in the /api/v1/risk response, so the frontend can
    distinguish "no hazards" from "source unavailable" and comply with the
    "Never fake calm" principle from the product steering.
    """

    source: str              # provider name, matches HazardAlert.source
    ok: bool
    alerts: list[HazardAlert]
    error: str | None        # None when ok=True; descriptive message when ok=False


class WeatherProvider(Protocol):
    """Protocol that every data-source adapter must satisfy.

    Implementations live in ``integrations/weather_providers/`` and must be
    registered in ``services/alert_engine.py``.
    """

    name: str  # e.g. "senamhi", "nws", "open_meteo"

    def covers(self, country_code: str) -> bool:
        """Return True if this provider has data for the given ISO-3166-1 alpha-2 country code."""
        ...

    def fetch_alerts(
        self, lat: float, lon: float, refresh: bool = False
    ) -> ProviderResult:
        """Return alerts for the given coordinates.

        ``refresh=True`` means the caller asked for fresh data (the user
        pressed "update location"): the provider must skip every cache it owns
        for this lookup and query its source again, so it can never silently
        answer with data computed for another place or moment. The alert engine
        only passes ``refresh`` to providers whose signature accepts it.

        Contract (MUST be followed by every implementation):

        - This method MUST NOT raise any exception to the caller.
          All errors — network timeouts, malformed responses, missing
          credentials, HTTP non-2xx, etc. — must be caught internally.
        - On failure: return ProviderResult(source=self.name, ok=False,
          alerts=[], error="<human-readable description>"). A provider that
          makes multiple independent requests may retain alerts from
          successful requests while reporting the failed ones in ``error``.
        - On success with no active alerts: return ProviderResult(
          source=self.name, ok=True, alerts=[], error=None).
          This is a valid, successful result that means the source was
          reachable and found no active hazards for that location.
        - Never return ok=True with an empty alerts list to mask a failure.
          The alert engine relies on ok=False to surface source failures and
          prevent "Never fake calm" violations.
        """
        ...

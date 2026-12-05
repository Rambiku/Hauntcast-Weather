"""Tests for the M4 alert engine (services/alert_engine.py).

Layout (later subtasks append new sections at the end of the file):

1. Helpers: FakeProvider, make_alert, result, build_registry, coverage fakes.
2. Hypothesis strategies: valid and malformed alerts.
3. Autouse fixture: clean engine caches and registry around every test.
4. Example tests, one class per concern.

No network access and no Supabase access: every provider is a fake.
"""
from __future__ import annotations

import dataclasses
import itertools
import time
from datetime import datetime, timezone
from typing import Any

import pytest
from hypothesis import assume, given, settings, strategies as st

from apps.weather.constants import VALID_HAZARD_SLUGS
from integrations.weather_providers.base import CurrentWeather, HazardAlert, ProviderResult
from services import alert_engine as engine
from services.alert_engine import (
    GLOBAL_DEADLINE_SECONDS,
    AlertsResult,
    SourceStatus,
    compute_alerts,
    select_providers,
)

# ---------------------------------------------------------------------------
# 1. Helpers
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class FakeProvider:
    """Provider double whose behavior is fully scripted by its fields."""

    name: str
    covers_result: bool | Exception = True
    fetch_result: ProviderResult | Exception | Any = None
    sleep_seconds: float = 0.0
    # Bookkeeping only; not part of the scripted behavior.
    fetch_calls: int = dataclasses.field(default=0, init=False, compare=False)

    def covers(self, country_code: str) -> bool:
        if isinstance(self.covers_result, Exception):
            raise self.covers_result
        return self.covers_result

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult:
        self.fetch_calls += 1
        if self.sleep_seconds:
            time.sleep(self.sleep_seconds)
        if isinstance(self.fetch_result, Exception):
            raise self.fetch_result
        return self.fetch_result


_id_counter = itertools.count(1)


def make_alert(**overrides: Any) -> HazardAlert:
    """Build a valid HazardAlert; any field can be overridden."""
    fields: dict[str, Any] = {
        "id": f"alert-{next(_id_counter)}",
        "hazard": "lluvia_intensa",
        "level": 2,
        "kind": "official",
        "source": "fake",
        "title": "Heavy rain",
        "description": "Heavy rain expected",
        "official_recommendation": None,
        "area_name": None,
        "starts_at": "2026-11-29T00:00:00Z",
        "ends_at": None,
        "source_url": None,
    }
    fields.update(overrides)
    return HazardAlert(**fields)


def result(
    source: str,
    alerts: Any = (),
    ok: bool = True,
    error: str | None = None,
) -> ProviderResult:
    """Build a ProviderResult with ``alerts`` as a list."""
    return ProviderResult(source=source, ok=ok, alerts=list(alerts), error=error)


def build_registry(*providers: FakeProvider) -> dict[str, FakeProvider]:
    return {p.name: p for p in providers}


# Coverage rules that mirror the real providers.
_COVERAGE: dict[str, set[str] | None] = {
    "senamhi": {"PE"},
    "nws": {"US"},
    "smn": {"MX"},
    "open_meteo": None,  # None means "covers every country"
    "usgs": None,
    "gdacs": None,
}


def coverage_fakes(**overrides: FakeProvider) -> dict[str, FakeProvider]:
    """Fakes named like the real providers, with the real coverage rules.

    Each fake answers ok with no alerts. Pass ``name=FakeProvider(...)`` to
    replace one of them.
    """
    fakes: dict[str, FakeProvider] = {}
    for name, countries in _COVERAGE.items():
        fakes[name] = FakeProvider(
            name=name,
            covers_result=True,
            fetch_result=result(name),
        )
        fakes[name].covers = (  # type: ignore[method-assign]
            (lambda code: True)
            if countries is None
            else (lambda code, c=countries: code in c)
        )
    fakes.update(overrides)
    return fakes


# ---------------------------------------------------------------------------
# 2. Hypothesis strategies
# ---------------------------------------------------------------------------

_SOURCES = ["senamhi", "nws", "smn", "open_meteo", "usgs", "gdacs"]
_SMALL_IDS = ["a", "b", "c"]
_HAZARDS = sorted(VALID_HAZARD_SLUGS)
_OPT_TEXT = st.one_of(st.none(), st.sampled_from(["x", "y", "zone"]))
_STARTS = st.one_of(
    st.none(),
    st.sampled_from(
        ["2026-11-28T00:00:00Z", "2026-11-29T00:00:00Z", "2026-11-30T12:00:00Z"]
    ),
)
_PROBABILITY = st.one_of(
    st.none(),
    st.floats(min_value=0, max_value=100, allow_nan=False, allow_infinity=False),
)


def valid_alert_strategy(small_id_space: bool = False) -> st.SearchStrategy[HazardAlert]:
    """Valid alerts. With ``small_id_space`` ids and sources collide often."""
    ids = (
        st.sampled_from(_SMALL_IDS)
        if small_id_space
        else st.text(min_size=1, max_size=8)
    )
    sources = st.sampled_from(_SOURCES[:2]) if small_id_space else st.sampled_from(_SOURCES)
    return st.builds(
        HazardAlert,
        id=ids,
        hazard=st.sampled_from(_HAZARDS),
        level=st.integers(min_value=0, max_value=4),
        kind=st.sampled_from(["official", "estimated"]),
        source=sources,
        title=st.text(max_size=10),
        description=st.text(max_size=20),
        official_recommendation=_OPT_TEXT,
        area_name=_OPT_TEXT,
        starts_at=_STARTS,
        ends_at=st.none(),
        source_url=_OPT_TEXT,
        probability_percent=_PROBABILITY,
    )


def _valid_alert_with(**field_strategies: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    """A valid alert with some fields replaced by values drawn from strategies."""
    return st.builds(
        lambda alert, extra: dataclasses.replace(alert, **extra),
        valid_alert_strategy(),
        st.fixed_dictionaries(field_strategies),
    )


def malformed_alert_strategy() -> st.SearchStrategy[Any]:
    """Objects the engine must classify as malformed."""
    not_an_alert = st.one_of(
        st.none(),
        st.integers(),
        st.text(),
        st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
        st.lists(st.integers(), max_size=2),
    )
    bad_hazard = st.one_of(
        st.lists(st.text(max_size=3), max_size=2),
        st.integers(),
        st.none(),
        st.text(max_size=12).filter(lambda s: s not in VALID_HAZARD_SLUGS),
    )
    bad_level = st.one_of(
        st.booleans(),
        st.floats(allow_nan=True, allow_infinity=True),
        st.text(max_size=3),
        st.none(),
        st.integers(max_value=-1),
        st.integers(min_value=5),
    )
    bad_kind = st.one_of(
        st.text(max_size=10).filter(lambda s: s not in ("official", "estimated")),
        st.none(),
        st.integers(),
    )
    non_str = st.one_of(st.none(), st.integers(), st.lists(st.integers(), max_size=2))
    non_str_not_none = st.one_of(st.integers(), st.lists(st.integers(), max_size=2))
    return st.one_of(
        not_an_alert,
        _valid_alert_with(hazard=bad_hazard),
        _valid_alert_with(level=bad_level),
        _valid_alert_with(kind=bad_kind),
        _valid_alert_with(id=non_str),
        _valid_alert_with(source=non_str),
        _valid_alert_with(starts_at=non_str_not_none),
    )


# ---------------------------------------------------------------------------
# 3. Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_engine_state():
    engine.clear_response_cache()
    engine.reset_registry()
    yield
    engine.clear_response_cache()
    engine.reset_registry()


# ---------------------------------------------------------------------------
# 4. Example tests
# ---------------------------------------------------------------------------


class TestProviderSelection:
    """Requirements 5.1 to 5.8: which providers are consulted per country."""

    @staticmethod
    def _sources(country: str) -> list[str]:
        res = compute_alerts(country, 0.0, 0.0, providers=coverage_fakes())
        return [s.source for s in res.sources_status]

    @pytest.mark.parametrize(
        "country, expected",
        [
            ("PE", ["senamhi", "open_meteo", "usgs", "gdacs"]),
            ("US", ["nws", "open_meteo", "usgs", "gdacs"]),
            ("MX", ["smn", "open_meteo", "usgs", "gdacs"]),
            ("ES", ["open_meteo", "usgs", "gdacs"]),
        ],
    )
    def test_statuses_match_country(self, country: str, expected: list[str]) -> None:
        sources = self._sources(country)
        assert sorted(sources) == sorted(expected)
        # Each consulted source appears exactly once.
        assert len(sources) == len(set(sources))

    @pytest.mark.parametrize(
        "country, absent",
        [
            ("PE", {"nws", "smn"}),
            ("US", {"senamhi", "smn"}),
            ("MX", {"senamhi", "nws"}),
            ("ES", {"senamhi", "nws", "smn"}),
        ],
    )
    def test_non_covering_provider_is_absent(self, country: str, absent: set[str]) -> None:
        assert absent.isdisjoint(self._sources(country))

    def test_all_statuses_ok_when_providers_answer(self) -> None:
        res = compute_alerts("PE", 0.0, 0.0, providers=coverage_fakes())
        assert isinstance(res, AlertsResult)
        assert all(s.ok and s.error is None for s in res.sources_status)
        assert res.overall_level == 0

    def test_covers_raising_is_reported_failed_and_not_fetched(self) -> None:
        broken = FakeProvider(
            name="nws",
            covers_result=ValueError("boom"),
            fetch_result=result("nws"),
        )
        fakes = coverage_fakes(nws=broken)
        res = compute_alerts("US", 0.0, 0.0, providers=fakes)

        statuses = {s.source: s for s in res.sources_status}
        assert statuses["nws"].ok is False
        assert statuses["nws"].error
        assert "boom" in statuses["nws"].error
        assert broken.fetch_calls == 0
        # Failure never fakes calm.
        assert res.overall_level == 2
        assert [s.source for s in res.sources_status].count("nws") == 1

    def test_select_providers_returns_consulted_and_failed_separately(self) -> None:
        broken = FakeProvider(name="nws", covers_result=RuntimeError("bad covers"))
        fakes = coverage_fakes(nws=broken)

        consulted, failed = select_providers("US", fakes)

        assert sorted(p.name for p in consulted) == ["gdacs", "open_meteo", "usgs"]
        assert len(failed) == 1
        assert isinstance(failed[0], SourceStatus)
        assert failed[0].source == "nws"
        assert failed[0].ok is False
        assert "bad covers" in (failed[0].error or "")
        # The failed provider is not in the consulted list.
        assert all(p.name != "nws" for p in consulted)


# ---------------------------------------------------------------------------
# 5. Example tests: failures, validation, expiry, levels (task 5.2)
# ---------------------------------------------------------------------------

import threading  # noqa: E402
from datetime import timedelta  # noqa: E402
from types import SimpleNamespace  # noqa: E402

_NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)


def _run(providers: dict, country: str = "ES", **kwargs: Any) -> AlertsResult:
    """compute_alerts with a fixed clock unless overridden."""
    kwargs.setdefault("now", _NOW)
    return compute_alerts(country, 0.0, 0.0, providers=providers, **kwargs)


def _status(res: AlertsResult, source: str) -> SourceStatus:
    return next(s for s in res.sources_status if s.source == source)


class TestProviderFailures:
    def test_provider_raising_is_failed_and_others_unaffected(self) -> None:
        good_alert = make_alert(source="usgs", level=2)
        fakes = coverage_fakes(
            open_meteo=FakeProvider(name="open_meteo", fetch_result=RuntimeError("kaput")),
            usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [good_alert])),
        )
        res = _run(fakes)
        bad = _status(res, "open_meteo")
        assert bad.ok is False and "kaput" in (bad.error or "")
        assert _status(res, "usgs").ok is True
        assert _status(res, "gdacs").ok is True
        assert res.alerts == [good_alert]

    @pytest.mark.parametrize("bad_value", [None, "text", 42, {"alerts": []}])
    def test_non_provider_result_is_failed_with_invalid_type_error(self, bad_value: Any) -> None:
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=bad_value))
        res = _run(fakes)
        st_ = _status(res, "usgs")
        assert st_.ok is False
        assert "invalid result type" in (st_.error or "")
        assert _status(res, "gdacs").ok is True

    @pytest.mark.parametrize("bad_alerts", [None, (make_alert(),)])
    def test_alerts_not_a_list_is_failed(self, bad_alerts: Any) -> None:
        pr = ProviderResult(source="usgs", ok=True, alerts=bad_alerts, error=None)
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=pr))
        res = _run(fakes)
        st_ = _status(res, "usgs")
        assert st_.ok is False
        assert "alerts is not a list" in (st_.error or "")
        assert res.alerts == []

    def test_partial_result_keeps_alert_and_provider_error(self) -> None:
        alert = make_alert(source="usgs", level=3)
        pr = result("usgs", [alert], ok=False, error="half done")
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=pr))
        res = _run(fakes)
        st_ = _status(res, "usgs")
        assert st_.ok is False
        assert st_.error == "half done"
        assert res.alerts == [alert]
        assert res.overall_level == 3

    def test_all_providers_fail_gives_level_2_and_no_alerts(self) -> None:
        fakes = coverage_fakes(
            **{
                n: FakeProvider(name=n, fetch_result=RuntimeError("down"))
                for n in ("open_meteo", "usgs", "gdacs")
            }
        )
        res = _run(fakes)
        assert res.alerts == []
        assert res.sources_status and all(not s.ok for s in res.sources_status)
        assert res.overall_level == 2

    def test_no_provider_covers_country_gives_level_2(self) -> None:
        fakes = {"nws": FakeProvider(name="nws", covers_result=False, fetch_result=result("nws"))}
        res = _run(fakes, country="PE")
        assert res.sources_status == []
        assert res.alerts == []
        assert res.overall_level == 2


class TestExpiryAndValidation:
    def test_expired_alert_dropped_without_failing_provider(self) -> None:
        expired = make_alert(source="usgs", ends_at=(_NOW - timedelta(hours=1)).isoformat())
        alive = make_alert(source="usgs", ends_at=(_NOW + timedelta(hours=1)).isoformat())
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [expired, alive])))
        res = _run(fakes)
        assert res.alerts == [alive]
        st_ = _status(res, "usgs")
        assert st_.ok is True and st_.error is None

    def test_malformed_alerts_dropped_and_provider_reported_with_count(self) -> None:
        valid = make_alert(source="usgs", level=2)
        bad = [
            make_alert(source="usgs", level=True),
            make_alert(source="usgs", hazard=[]),
            {"not": "an alert"},
            make_alert(source="usgs", kind="x"),
            make_alert(source="usgs", id=123),
        ]
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [valid, *bad])))
        res = _run(fakes)
        assert res.alerts == [valid]
        st_ = _status(res, "usgs")
        assert st_.ok is False
        assert "5" in (st_.error or "") and "malformed" in (st_.error or "")

    def test_malformed_on_already_failed_provider_preserves_original_error(self) -> None:
        pr = result("usgs", [make_alert(source="usgs", level=99)], ok=False, error="upstream 500")
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=pr))
        res = _run(fakes)
        st_ = _status(res, "usgs")
        assert st_.ok is False
        assert (st_.error or "").startswith("upstream 500")
        assert "malformed" in (st_.error or "")

    def test_ends_at_without_offset_is_utc_and_dropped(self) -> None:
        old = make_alert(source="usgs", ends_at="2020-01-01T00:00:00")
        res = _run(coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [old]))))
        assert res.alerts == []

    @pytest.mark.parametrize("ends_at", [12345, "garbage", None])
    def test_unreadable_or_missing_ends_at_is_kept(self, ends_at: Any) -> None:
        alert = make_alert(source="usgs", ends_at=ends_at)
        res = _run(coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [alert]))))
        assert res.alerts == [alert]

    def test_naive_now_does_not_raise(self) -> None:
        old = make_alert(source="usgs", ends_at="2020-01-01T00:00:00Z")
        keep = make_alert(source="usgs", ends_at="2999-01-01T00:00:00Z")
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [old, keep])))
        res = _run(fakes, now=datetime(2026, 11, 29, 12, 0, 0))
        assert res.alerts == [keep]


class TestOverallLevelExamples:
    def test_only_level_zero_alerts_all_ok_is_zero(self) -> None:
        zero = make_alert(source="usgs", level=0)
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [zero])))
        res = _run(fakes)
        assert res.alerts == [zero]
        assert res.overall_level == 0

    def test_only_level_zero_alerts_with_failed_provider_is_two(self) -> None:
        zero = make_alert(source="usgs", level=0)
        fakes = coverage_fakes(
            usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [zero])),
            gdacs=FakeProvider(name="gdacs", fetch_result=RuntimeError("down")),
        )
        assert _run(fakes).overall_level == 2

    def test_level_three_alert_with_failed_provider_stays_three(self) -> None:
        three = make_alert(source="usgs", level=3)
        fakes = coverage_fakes(
            usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [three])),
            gdacs=FakeProvider(name="gdacs", fetch_result=RuntimeError("down")),
        )
        assert _run(fakes).overall_level == 3

    def test_estimated_level_four_is_capped_to_three(self) -> None:
        est = make_alert(source="open_meteo", kind="estimated", level=4)
        fakes = coverage_fakes(open_meteo=FakeProvider(name="open_meteo", fetch_result=result("open_meteo", [est])))
        res = _run(fakes)
        assert [a.level for a in res.alerts] == [3]
        assert res.overall_level == 3
        assert est.level == 4  # input not mutated

    def test_official_level_four_stays_four(self) -> None:
        off = make_alert(source="usgs", kind="official", level=4)
        fakes = coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [off])))
        res = _run(fakes)
        assert [a.level for a in res.alerts] == [4]
        assert res.overall_level == 4

    def test_official_recommendation_passes_through_untouched(self) -> None:
        text = "  Evite zonas bajas.\nSiga a INDECI.  "
        alert = make_alert(source="usgs", official_recommendation=text)
        res = _run(coverage_fakes(usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [alert]))))
        assert res.alerts[0].official_recommendation == text


class TestGlobalDeadline:
    def test_slow_provider_times_out_and_fast_one_is_returned(self) -> None:
        fast_alert = make_alert(source="usgs", level=2)
        fakes = coverage_fakes(
            open_meteo=FakeProvider(name="open_meteo", fetch_result=result("open_meteo"), sleep_seconds=2),
            usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [fast_alert])),
        )
        t0 = time.monotonic()
        res = _run(fakes, deadline_seconds=0.2)
        assert time.monotonic() - t0 < 1.0
        slow = _status(res, "open_meteo")
        assert slow.ok is False and slow.error == "timeout"
        assert res.alerts == [fast_alert]

    def test_patched_global_deadline_is_read_at_call_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(engine, "GLOBAL_DEADLINE_SECONDS", 0.2)
        fakes = coverage_fakes(
            open_meteo=FakeProvider(name="open_meteo", fetch_result=result("open_meteo"), sleep_seconds=2),
        )
        t0 = time.monotonic()
        res = _run(fakes)
        assert time.monotonic() - t0 < 1.0
        slow = _status(res, "open_meteo")
        assert slow.ok is False and slow.error == "timeout"


class TestOrderingAndDedupe:
    def test_order_level_desc_official_first_starts_at_asc(self) -> None:
        a_low = make_alert(id="a", level=1, kind="official", starts_at="2026-11-29T00:00:00Z")
        b_est = make_alert(id="b", level=3, kind="estimated", starts_at="2026-11-29T00:00:00Z")
        c_off = make_alert(id="c", level=3, kind="official", starts_at="2026-11-29T05:00:00Z")
        d_off_early = make_alert(id="d", level=3, kind="official", starts_at="2026-11-29T01:00:00Z")
        out = engine.sort_alerts([a_low, b_est, c_off, d_off_early])
        assert [a.id for a in out] == ["d", "c", "b", "a"]

    def test_two_estimated_alerts_same_id_different_source_order_is_stable(self) -> None:
        x = make_alert(id="same", source="open_meteo", kind="estimated", level=2, starts_at="2026-11-29T00:00:00Z")
        y = make_alert(id="same", source="gdacs", kind="estimated", level=2, starts_at="2026-11-29T00:00:00Z")
        assert engine.sort_alerts([x, y]) == engine.sort_alerts([y, x])
        assert engine.dedupe([x, y]) != []
        assert len(engine.dedupe([x, y])) == 2

    def test_dedupe_same_source_and_id_keeps_higher_level(self) -> None:
        low = make_alert(id="k", source="nws", level=1)
        high = make_alert(id="k", source="nws", level=3)
        assert engine.dedupe([low, high]) == [high]
        assert engine.dedupe([high, low]) == [high]

    def test_estimated_not_removed_by_official_for_same_hazard(self) -> None:
        off = make_alert(id="o", source="senamhi", kind="official", hazard="lluvia_intensa", level=3)
        est = make_alert(id="e", source="open_meteo", kind="estimated", hazard="lluvia_intensa", level=2)
        out = engine.dedupe([off, est])
        assert sorted(a.id for a in out) == ["e", "o"]

    def test_duplicates_differing_only_in_area_name_pick_same_winner(self) -> None:
        a = make_alert(id="z", source="nws", level=2, area_name="North")
        b = make_alert(id="z", source="nws", level=2, area_name="South")
        assert engine.dedupe([a, b]) == engine.dedupe([b, a])
        assert len(engine.dedupe([a, b])) == 1


class TestResponseCache:
    def test_round_trip(self) -> None:
        payload = {"overall_level": 1}
        engine.set_cached_response(-12.04, -77.03, payload, degraded=False)
        assert engine.get_cached_response(-12.04, -77.03) == payload

    def test_miss_returns_none(self) -> None:
        assert engine.get_cached_response(10.0, 10.0) is None

    def test_practically_same_point_shares_entry(self) -> None:
        payload = {"overall_level": 2}
        engine.set_cached_response(-12.04100, -77.03100, payload, degraded=False)
        assert engine.get_cached_response(-12.041004, -77.030996) == payload

    def test_points_003_degrees_apart_do_not_share_entry(self) -> None:
        engine.set_cached_response(-12.04, -77.03, {"overall_level": 2}, degraded=False)
        assert engine.get_cached_response(-12.07, -77.03) is None
        assert engine.get_cached_response(-12.04, -77.06) is None

    def test_cache_key_uses_four_decimals(self) -> None:
        assert engine._response_cache_key(-12.04, -77.03) == "risk:-12.0400:-77.0300"
        assert engine._response_cache_key(-12.0400, -77.03004) == engine._response_cache_key(
            -12.04, -77.03
        )
        assert engine._response_cache_key(-12.04, -77.0301) != engine._response_cache_key(
            -12.04, -77.03
        )

    def test_refresh_bypasses_cache_read(self) -> None:
        engine.set_cached_response(1.0, 1.0, {"v": 1}, degraded=False)
        assert engine.get_cached_response(1.0, 1.0, refresh=True) is None
        assert engine.get_cached_response(1.0, 1.0) == {"v": 1}

    def test_ttl_ok_is_600_and_degraded_is_60(self, monkeypatch: pytest.MonkeyPatch) -> None:
        clock = {"t": 1000.0}
        monkeypatch.setattr(engine, "time", SimpleNamespace(monotonic=lambda: clock["t"]))

        engine.set_cached_response(1.0, 1.0, {"v": "ok"}, degraded=False)
        engine.set_cached_response(20.0, 20.0, {"v": "bad"}, degraded=True)

        clock["t"] = 1059.0
        assert engine.get_cached_response(1.0, 1.0) == {"v": "ok"}
        assert engine.get_cached_response(20.0, 20.0) == {"v": "bad"}

        clock["t"] = 1061.0
        assert engine.get_cached_response(1.0, 1.0) == {"v": "ok"}
        assert engine.get_cached_response(20.0, 20.0) is None

        clock["t"] = 1601.0
        assert engine.get_cached_response(1.0, 1.0) is None

    def test_clear_response_cache_empties_it(self) -> None:
        engine.set_cached_response(3.0, 3.0, {"v": 1}, degraded=False)
        engine.clear_response_cache()
        assert engine.get_cached_response(3.0, 3.0) is None


class TestRegistry:
    def test_lazy_build_happens_once_and_returns_same_object(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[int] = []

        def fake_build() -> dict:
            calls.append(1)
            return {"x": FakeProvider(name="x")}

        monkeypatch.setattr(engine, "_build_registry", fake_build)
        assert calls == []
        first = engine.get_registry()
        second = engine.get_registry()
        assert first is second
        assert len(calls) == 1

    def test_concurrent_first_calls_build_exactly_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[int] = []
        calls_lock = threading.Lock()

        def slow_build() -> dict:
            with calls_lock:
                calls.append(1)
            time.sleep(0.1)
            return {"x": FakeProvider(name="x")}

        monkeypatch.setattr(engine, "_build_registry", slow_build)
        n = 8
        barrier = threading.Barrier(n)
        got: list[dict] = []

        def worker() -> None:
            barrier.wait()
            got.append(engine.get_registry())

        threads = [threading.Thread(target=worker) for _ in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(calls) == 1
        assert len(got) == n
        assert all(r is got[0] for r in got)

    def test_reset_registry_forces_rebuild(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[int] = []

        def fake_build() -> dict:
            calls.append(1)
            return {"x": FakeProvider(name="x")}

        monkeypatch.setattr(engine, "_build_registry", fake_build)
        first = engine.get_registry()
        engine.reset_registry()
        second = engine.get_registry()
        assert len(calls) == 2
        assert first is not second

    def test_injected_providers_returned_without_memoizing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[int] = []

        def fake_build() -> dict:
            calls.append(1)
            return {"real": FakeProvider(name="real")}

        monkeypatch.setattr(engine, "_build_registry", fake_build)
        injected = {"fake": FakeProvider(name="fake")}
        assert engine.get_registry(providers=injected) is injected
        assert calls == []
        # The injected registry was not memoized: a plain call builds the real one.
        assert engine.get_registry() is not injected
        assert len(calls) == 1


# ---------------------------------------------------------------------------
# 6. Endpoint tests and import isolation (task 5.3)
# ---------------------------------------------------------------------------

import re  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from contextlib import ExitStack, contextmanager  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402

from django.urls import reverse  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from apps.locations.external import ExternalServiceError  # noqa: E402
from core.supabase_client import SupabaseNotConfiguredError  # noqa: E402

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_VIEWS = "apps.alerts.views"
_ALERT_FIELDS = {
    "id", "hazard", "level", "kind", "source", "title", "description",
    "official_recommendation", "area_name", "starts_at", "ends_at", "source_url",
    "issued_at", "issued_precision", "peak_starts_at", "peak_ends_at",
    "probability_percent", "probability_basis", "intensity", "scope",
    "resolution_km", "distance_km",
}
_RESPONSE_KEYS = {
    "location", "overall_level", "updated_at", "sources_status",
    "current_weather", "alerts", "recommendations", "emergency_numbers",
}
_REAL_COMPUTE_ALERTS = engine.compute_alerts
_LOCATION = {"lat": 40.0, "lon": -3.0, "country_code": "ES", "region": "Madrid", "city": "Madrid"}
_EMERGENCY = [{"service": "Emergencias", "number": "112"}]


def _risk_client() -> APIClient:
    return APIClient(SERVER_NAME="localhost")


@contextmanager
def _risk_env(
    fakes: dict | None = None,
    *,
    location: Any = None,
    recommendations: Any = None,
    emergency: Any = None,
    compute: Any = None,
    get_cached: Any = None,
    current_weather: Any = None,
):
    """Patch everything RiskView touches and yield a namespace of the mocks.

    ``fakes`` drives the real engine through a wrapper that injects
    ``providers=fakes``. ``compute`` replaces compute_alerts entirely.
    ``recommendations`` / ``emergency`` may be a value, a callable
    (side_effect) or an Exception instance.
    """
    fakes = fakes if fakes is not None else coverage_fakes()
    location = _LOCATION if location is None else location
    emergency = _EMERGENCY if emergency is None else emergency

    def real_with_fakes(country_code, lat, lon, **kwargs):
        return _REAL_COMPUTE_ALERTS(country_code, lat, lon, providers=fakes, **kwargs)

    def _configure(mock: MagicMock, value: Any) -> None:
        if isinstance(value, Exception) or callable(value):
            mock.side_effect = value
        else:
            mock.return_value = value

    with ExitStack() as stack:
        ns = SimpleNamespace()
        ns.resolve = stack.enter_context(patch(f"{_VIEWS}.resolve_location"))
        _configure(ns.resolve, location)
        if compute is None:
            ns.compute = stack.enter_context(
                patch(f"{_VIEWS}.alert_engine.compute_alerts", side_effect=real_with_fakes)
            )
        else:
            ns.compute = stack.enter_context(
                patch(f"{_VIEWS}.alert_engine.compute_alerts", side_effect=compute)
            )
        ns.get_cached = stack.enter_context(
            patch(f"{_VIEWS}.alert_engine.get_cached_response", return_value=get_cached)
        )
        ns.weather = stack.enter_context(
            patch(f"{_VIEWS}.alert_engine.get_current_weather")
        )
        _configure(
            ns.weather,
            current_weather
            if current_weather is not None
            else CurrentWeather(status="ok", source="open_meteo", temperature_c=21.5),
        )
        ns.set_cached = stack.enter_context(
            patch(f"{_VIEWS}.alert_engine.set_cached_response")
        )
        ns.rec = stack.enter_context(
            patch(f"{_VIEWS}._recommendation_repo.get_by_slug_and_country")
        )
        _configure(
            ns.rec,
            recommendations
            if recommendations is not None
            else (lambda slug, country: {"before": [f"prep {slug}"]}),
        )
        ns.emerg = stack.enter_context(patch(f"{_VIEWS}._emergency_repo.list_by_country"))
        _configure(ns.emerg, emergency)
        yield ns


def _risk_fakes_with_alerts() -> dict:
    official = make_alert(id="h1", hazard="huayco", level=3, kind="official", source="usgs")
    estimated = make_alert(
        id="e1", hazard="lluvia_intensa", level=2, kind="estimated", source="open_meteo"
    )
    return coverage_fakes(
        usgs=FakeProvider(name="usgs", fetch_result=result("usgs", [official])),
        open_meteo=FakeProvider(name="open_meteo", fetch_result=result("open_meteo", [estimated])),
    )


def _get(params: dict | None = None):
    return _risk_client().get(
        "/api/v1/risk", {"lat": "40", "lon": "-3"} if params is None else params
    )


class TestRiskEndpoint:
    @pytest.mark.parametrize(
        "params, message",
        [
            ({"lon": "-3"}, "lat"),
            ({"lat": "abc", "lon": "-3"}, "lat"),
            ({"lat": "40"}, "lon"),
            ({"lat": "40", "lon": "abc"}, "lon"),
            ({"lat": "abc", "lon": "abc"}, "lat"),
            ({}, "lat"),
        ],
    )
    def test_missing_or_invalid_parameter_gives_400(self, params: dict, message: str) -> None:
        with _risk_env() as env:
            resp = _get(params)
        assert resp.status_code == 400
        assert resp.json() == {"error": f"Missing or invalid parameter: {message}"}
        env.resolve.assert_not_called()

    @pytest.mark.parametrize(
        "params",
        [
            {"lat": "91", "lon": "0"},
            {"lat": "0", "lon": "181"},
            {"lat": "nan", "lon": "0"},
            {"lat": "0", "lon": "inf"},
        ],
    )
    def test_out_of_range_or_non_finite_coordinates_give_400(self, params: dict) -> None:
        with _risk_env() as env:
            resp = _get(params)
        assert resp.status_code == 400
        assert resp.json() == {"error": "Coordinates out of range"}
        env.resolve.assert_not_called()

    def test_location_failure_gives_503_without_engine_or_cache(self) -> None:
        with _risk_env(location=ExternalServiceError("nominatim", "boom")) as env:
            resp = _get()
        assert resp.status_code == 503
        assert resp.json() == {"error": "Location service unavailable", "detail": "boom"}
        env.compute.assert_not_called()
        env.set_cached.assert_not_called()

    def test_happy_path_has_contract_shape(self) -> None:
        def rec(slug: str, country: str) -> Any:
            return {"before": ["x"]} if slug == "huayco" else None

        with _risk_env(_risk_fakes_with_alerts(), recommendations=rec) as env:
            resp = _get()
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == _RESPONSE_KEYS
        assert body["overall_level"] == 3
        assert body["alerts"] and len(body["alerts"]) == 2
        for alert in body["alerts"]:
            assert set(alert) == _ALERT_FIELDS
        assert body["sources_status"]
        for st_ in body["sources_status"]:
            assert set(st_) == {"source", "ok", "error"}
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", body["updated_at"])
        assert body["recommendations"] == {"huayco": {"before": ["x"]}}
        assert "lluvia_intensa" not in body["recommendations"]
        assert body["emergency_numbers"] == _EMERGENCY
        env.compute.assert_called_once()

    def test_no_alerts_all_providers_ok_is_level_zero(self) -> None:
        with _risk_env() as _:
            body = _get().json()
        assert body["overall_level"] == 0
        assert body["alerts"] == []
        assert body["recommendations"] == {}

    def test_no_alerts_with_failed_provider_is_level_two(self) -> None:
        fakes = coverage_fakes(gdacs=FakeProvider(name="gdacs", fetch_result=RuntimeError("down")))
        with _risk_env(fakes):
            body = _get().json()
        assert body["overall_level"] == 2
        gdacs = next(s for s in body["sources_status"] if s["source"] == "gdacs")
        assert gdacs["ok"] is False

    @pytest.mark.parametrize(
        "exc", [Exception("rec boom"), SupabaseNotConfiguredError("not configured")]
    )
    def test_recommendations_failure_degrades_to_auxiliary_status(self, exc: Exception) -> None:
        with _risk_env(_risk_fakes_with_alerts(), recommendations=exc):
            body = _get().json()
        assert body["recommendations"] == {}
        assert body["overall_level"] == 3
        last = body["sources_status"][-1]
        # The raw exception text stays in the log; the response only says the source failed.
        assert last == {"source": "recommendations", "ok": False, "error": "Data source unavailable"}
        assert str(exc) not in str(body)
        provider_sources = [s["source"] for s in body["sources_status"][:-1]]
        assert "recommendations" not in provider_sources

    @pytest.mark.parametrize(
        "exc", [Exception("em boom"), SupabaseNotConfiguredError("not configured")]
    )
    def test_emergency_failure_degrades_to_auxiliary_status(self, exc: Exception) -> None:
        with _risk_env(_risk_fakes_with_alerts(), emergency=exc):
            body = _get().json()
        assert body["emergency_numbers"] == []
        assert body["overall_level"] == 3
        last = body["sources_status"][-1]
        assert last["source"] == "emergency_numbers"
        assert last["ok"] is False
        assert last["error"] == "Data source unavailable"
        assert str(exc) not in str(body)

    def test_both_auxiliary_failures_keep_order_after_providers(self) -> None:
        with _risk_env(
            _risk_fakes_with_alerts(),
            recommendations=Exception("a"),
            emergency=Exception("b"),
        ):
            body = _get().json()
        sources = [s["source"] for s in body["sources_status"]]
        assert sources[-2:] == ["recommendations", "emergency_numbers"]

    def test_location_coordinates_are_those_of_this_request_uncached(self) -> None:
        other = {**_LOCATION, "lat": 1.0, "lon": 2.0}
        with _risk_env(location=other):
            body = _get({"lat": "40.123", "lon": "-3.456"}).json()
        assert body["location"]["lat"] == 40.123
        assert body["location"]["lon"] == -3.456
        assert body["location"]["country_code"] == "ES"

    def test_location_coordinates_are_those_of_this_request_on_cache_hit(self) -> None:
        cached = {
            "location": {**_LOCATION, "lat": 1.0, "lon": 2.0},
            "overall_level": 1,
        }
        with _risk_env(get_cached=cached) as env:
            body = _get({"lat": "40.123", "lon": "-3.456"}).json()
        assert body["location"]["lat"] == 40.123
        assert body["location"]["lon"] == -3.456
        assert body["overall_level"] == 1
        env.compute.assert_not_called()

    def test_cache_hit_returns_payload_without_computing(self) -> None:
        cached = {"location": dict(_LOCATION), "overall_level": 4, "alerts": []}
        with _risk_env(get_cached=cached) as env:
            resp = _get()
        assert resp.status_code == 200
        assert resp.json() == {**cached, "location": {**_LOCATION, "lat": 40.0, "lon": -3.0}}
        env.compute.assert_not_called()
        env.set_cached.assert_not_called()

    def test_cache_store_not_degraded_when_everything_ok(self) -> None:
        with _risk_env() as env:
            _get()
        env.set_cached.assert_called_once()
        assert env.set_cached.call_args.kwargs["degraded"] is False

    def test_cache_store_degraded_when_provider_failed(self) -> None:
        fakes = coverage_fakes(gdacs=FakeProvider(name="gdacs", fetch_result=RuntimeError("down")))
        with _risk_env(fakes) as env:
            _get()
        assert env.set_cached.call_args.kwargs["degraded"] is True

    def test_cache_store_degraded_when_auxiliary_failed(self) -> None:
        with _risk_env(_risk_fakes_with_alerts(), emergency=Exception("x")) as env:
            _get()
        assert env.set_cached.call_args.kwargs["degraded"] is True

    def test_unexpected_engine_exception_gives_503(self) -> None:
        with _risk_env(compute=RuntimeError("x")):
            resp = _get()
        assert resp.status_code == 503
        assert resp.json() == {"error": "Risk engine unavailable", "detail": "Unexpected error"}

    def test_every_response_body_is_non_empty_json(self) -> None:
        scenarios = [
            (dict(), {"lat": "abc", "lon": "1"}),
            (dict(), {"lat": "1", "lon": "abc"}),
            (dict(), {"lat": "91", "lon": "0"}),
            (dict(location=ExternalServiceError("nominatim", "boom")), None),
            (dict(compute=RuntimeError("x")), None),
            (dict(), None),
        ]
        for env_kwargs, params in scenarios:
            with _risk_env(**env_kwargs):
                resp = _get(params)
            data = resp.json()
            assert isinstance(data, dict) and data

    def test_reverse_risk_resolves_to_api_path(self) -> None:
        assert reverse("risk") == "/api/v1/risk"


class TestEngineImportIsolation:
    def test_import_has_no_httpx(self) -> None:
        code = (
            "import sys, services.alert_engine; "
            "assert 'httpx' not in sys.modules and 'django' not in sys.modules "
            "and 'supabase' not in sys.modules"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=_PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr

    def test_import_does_not_build_registry(self) -> None:
        code = (
            "import services.alert_engine as e; "
            "assert e._registry is None"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=_PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr


# ---------------------------------------------------------------------------
# 7. Property tests (task 5.4)
# ---------------------------------------------------------------------------


_NOW = datetime(2026, 11, 29, 6, 0, 0, tzinfo=timezone.utc)


# Feature: m4-alert-engine, Property 1: Overall level reflects the final alert set, never fakes calm
@settings(max_examples=100, deadline=None)
@given(
    alerts=st.lists(valid_alert_strategy(), max_size=8),
    statuses=st.lists(
        st.booleans().map(lambda ok: engine.SourceStatus("p", ok, None if ok else "err")),
        max_size=6,
    ),
)
def test_property_overall_level(alerts: list[HazardAlert], statuses: list) -> None:
    """**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.7**"""
    result_level = engine.compute_overall_level(alerts, statuses)
    max_level = max((a.level for a in alerts), default=0)

    if max_level > 0:
        expected = max_level
    elif not statuses:
        expected = 2
    elif any(not s.ok for s in statuses):
        expected = 2
    else:
        expected = 0

    assert result_level == expected
    assert type(result_level) is int
    assert 0 <= result_level <= 4
    assert result_level >= max_level


# ---------------------------------------------------------------------------
# 8. Property tests (task 5.5)
# ---------------------------------------------------------------------------
# Feature: m4-alert-engine, Property 2: Estimated alerts never exceed the cap; official alerts are untouched
@settings(max_examples=100, deadline=None)
@given(alerts=st.lists(valid_alert_strategy(), max_size=10))
def test_property_estimated_cap_and_official_untouched(alerts: list[HazardAlert]) -> None:
    """**Validates: Requirements 10.1, 10.2, 10.3**"""
    snapshot_levels = [a.level for a in alerts]
    snapshot_objects = list(alerts)
    snapshot_copies = [dataclasses.replace(a) for a in alerts]

    out = engine.apply_estimated_cap(alerts)

    assert len(out) == len(alerts)
    for orig, res in zip(alerts, out):
        assert dataclasses.replace(orig, level=res.level) == res
        if orig.kind == "estimated":
            assert res.level <= 3
            assert res.level == min(orig.level, 3)
        else:
            assert res.level == orig.level
            assert res == orig

    # Input list and its alert objects are not mutated.
    assert len(alerts) == len(snapshot_objects)
    assert all(a is b for a, b in zip(alerts, snapshot_objects))
    assert [a.level for a in alerts] == snapshot_levels
    assert alerts == snapshot_copies


@settings(max_examples=100, deadline=None)
@given(alerts=st.lists(valid_alert_strategy(), max_size=10))
def test_property_estimated_never_above_three_end_to_end(alerts: list[HazardAlert]) -> None:
    """**Validates: Requirements 10.1, 10.2, 10.3**"""
    engine.clear_response_cache()
    fake = FakeProvider(
        name="fake",
        fetch_result=ProviderResult(source="fake", ok=True, alerts=list(alerts), error=None),
    )
    res = compute_alerts("ES", 0.0, 0.0, providers={"fake": fake})
    for a in res.alerts:
        if a.kind == "estimated":
            assert a.level <= 3


# ---------------------------------------------------------------------------
# 9. Property tests (task 5.6): dedupe and sort
# ---------------------------------------------------------------------------


@st.composite
def _duplicate_family(draw: st.DrawFn) -> list[HazardAlert]:
    """Alerts derived from one base alert with dataclasses.replace.

    Variants share (source, id) and differ only in area_name, source_url,
    official_recommendation (and sometimes level or kind). Other variants keep
    the same id under a different source.
    """
    base = draw(valid_alert_strategy(small_id_space=True))
    variants = [base]
    for _ in range(draw(st.integers(min_value=1, max_value=5))):
        changes: dict[str, Any] = {
            "area_name": draw(_OPT_TEXT),
            "source_url": draw(_OPT_TEXT),
            "official_recommendation": draw(_OPT_TEXT),
        }
        if draw(st.booleans()):
            changes["level"] = draw(st.integers(min_value=0, max_value=4))
        if draw(st.booleans()):
            changes["kind"] = draw(st.sampled_from(["official", "estimated"]))
        if draw(st.booleans()):
            changes["source"] = draw(st.sampled_from(_SOURCES[:3]))
        variants.append(dataclasses.replace(base, **changes))
    return variants


def _dedupe_input_strategy() -> st.SearchStrategy[list[HazardAlert]]:
    families = st.lists(_duplicate_family(), max_size=3).map(
        lambda fams: [a for fam in fams for a in fam]
    )
    plain = st.lists(valid_alert_strategy(small_id_space=True), max_size=12)
    return st.one_of(plain, families, st.tuples(plain, families).map(lambda t: t[0] + t[1]))


def _keys(alerts: list[HazardAlert]) -> list[tuple[str, ...]]:
    return sorted(engine._total_key(a) for a in alerts)


# Feature: m4-alert-engine, Property 3: Dedupe is idempotent and independent of input order
@settings(max_examples=100, deadline=None)
@given(x=_dedupe_input_strategy())
def test_property_dedupe_idempotent(x: list[HazardAlert]) -> None:
    """**Validates: Requirements 11.3, 11.5**"""
    once = engine.dedupe(x)
    twice = engine.dedupe(once)
    assert _keys(twice) == _keys(once)
    assert len(once) <= len(x)


# Feature: m4-alert-engine, Property 3: Dedupe is idempotent and independent of input order
@settings(max_examples=100, deadline=None)
@given(x=_dedupe_input_strategy())
def test_property_dedupe_unique_keys(x: list[HazardAlert]) -> None:
    """**Validates: Requirements 11.3, 11.5**"""
    out = engine.dedupe(x)
    out_keys = [(a.source, a.id) for a in out]
    assert len(out_keys) == len(set(out_keys))
    assert set(out_keys) == {(a.source, a.id) for a in x}
    for a in out:
        group = [b for b in x if (b.source, b.id) == (a.source, a.id)]
        assert a.level == max(b.level for b in group)
        assert any(engine._total_key(a) == engine._total_key(b) for b in group)


# Feature: m4-alert-engine, Property 3: Dedupe is idempotent and independent of input order
@settings(max_examples=100, deadline=None)
@given(data=st.data(), x=_dedupe_input_strategy())
def test_property_pipeline_permutation_invariant(data: st.DataObject, x: list[HazardAlert]) -> None:
    """**Validates: Requirements 11.5, 11.7**"""
    y = data.draw(st.permutations(x))
    assert engine.sort_alerts(engine.dedupe(y)) == engine.sort_alerts(engine.dedupe(x))


# Feature: m4-alert-engine, Property 3: Dedupe is idempotent and independent of input order
@settings(max_examples=100, deadline=None)
@given(x=_dedupe_input_strategy())
def test_property_sort_order_contract(x: list[HazardAlert]) -> None:
    """**Validates: Requirements 11.6** (updated for the M5b priority rule)."""
    now = _NOW
    out = engine.sort_alerts(x, now)
    assert _keys(out) == _keys(x)
    for prev, cur in zip(out, out[1:]):
        assert prev.level >= cur.level
        if prev.level == cur.level:
            prev_rank = 0 if prev.kind == "official" else 1
            cur_rank = 0 if cur.kind == "official" else 1
            assert prev_rank <= cur_rank
            if prev_rank == cur_rank:
                p_prev = prev.probability_percent
                p_cur = cur.probability_percent
                if p_prev is None:
                    assert p_cur is None   # unknown never before known
                elif p_cur is not None:
                    assert p_prev >= p_cur
        assert engine._priority_key(prev, now) <= engine._priority_key(cur, now)


# Feature: m4-alert-engine, Property 3: Dedupe is idempotent and independent of input order
@settings(max_examples=100, deadline=None)
@given(x=_dedupe_input_strategy())
def test_property_estimated_never_dropped_for_official(x: list[HazardAlert]) -> None:
    """**Validates: Requirements 11.4**"""
    out_keys = {engine._total_key(a) for a in engine.dedupe(x)}
    for i, a in enumerate(x):
        if a.kind != "estimated":
            continue
        shared = any(
            j != i and (b.source, b.id) == (a.source, a.id) for j, b in enumerate(x)
        )
        if not shared:
            assert engine._total_key(a) in out_keys


# ---------------------------------------------------------------------------
# 10. Property tests (task 5.7): the engine never raises
# ---------------------------------------------------------------------------

import json  # noqa: E402

_P4_ENDS_AT = [
    None,
    "2999-01-01T00:00:00Z",
    "2000-01-01T00:00:00Z",
    "2999-01-01T00:00:00",
    "2000-01-01T00:00:00",
    12345,
    "garbage",
]
_P4_FETCH_KINDS = [
    "valid", "valid", "valid",
    "partial", "mixed", "mixed",
    "alerts_none", "alerts_tuple", "none", "string", "int",
    "error_not_str", "raises",
]
_P4_COUNTRIES = ["PE", "US", "", "X" * 5000]


def _p4_valid_alert() -> st.SearchStrategy[HazardAlert]:
    return st.builds(
        lambda alert, ends_at: dataclasses.replace(alert, ends_at=ends_at),
        valid_alert_strategy(small_id_space=True),
        st.sampled_from(_P4_ENDS_AT),
    )


@st.composite
def _p4_providers(draw: st.DrawFn) -> list[FakeProvider]:
    count = draw(st.integers(min_value=0, max_value=6))
    # Slow providers are rare (about 1% of examples) and capped at one.
    slow_index = draw(st.integers(0, 99)) if count else 99
    providers: list[FakeProvider] = []
    for i in range(count):
        name = f"p{i}"
        covers = draw(
            st.sampled_from(
                [True, True, False, ValueError("covers boom"), RuntimeError("covers boom")]
            )
        )
        kind = draw(st.sampled_from(_P4_FETCH_KINDS))
        sleep = 0.0
        fetch: Any
        if kind == "valid":
            fetch = result(name, draw(st.lists(_p4_valid_alert(), max_size=4)))
        elif kind == "partial":
            fetch = result(name, draw(st.lists(_p4_valid_alert(), max_size=4)), ok=False, error="partial")
        elif kind == "mixed":
            items = draw(
                st.lists(st.one_of(_p4_valid_alert(), malformed_alert_strategy()), max_size=6)
            )
            fetch = ProviderResult(source=name, ok=True, alerts=items, error=None)
        elif kind == "alerts_none":
            fetch = ProviderResult(source=name, ok=True, alerts=None, error=None)
        elif kind == "alerts_tuple":
            fetch = ProviderResult(source=name, ok=True, alerts=(make_alert(),), error=None)
        elif kind == "none":
            fetch = None
        elif kind == "string":
            fetch = "not a result"
        elif kind == "int":
            fetch = 42
        elif kind == "error_not_str":
            fetch = ProviderResult(
                source=name, ok=False, alerts=[], error=draw(st.sampled_from([123, ["x"], {"a": 1}]))
            )
        else:
            fetch = draw(st.sampled_from([ValueError("fetch boom"), RuntimeError("fetch boom")]))
        if i == slow_index % max(count, 1) and slow_index == 0:
            sleep = 1.0
            fetch = result(name)
        providers.append(
            FakeProvider(name=name, covers_result=covers, fetch_result=fetch, sleep_seconds=sleep)
        )
    return providers


# Feature: m4-alert-engine, Property 4: The engine never raises and always returns a valid overall level
@settings(max_examples=100, deadline=None)
@given(
    providers=_p4_providers(),
    country=st.sampled_from(_P4_COUNTRIES),
    now=st.sampled_from(
        [None, datetime(2026, 11, 29, 12, 0, 0), datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)]
    ),
)
def test_property_engine_never_raises(
    providers: list[FakeProvider], country: str, now: datetime | None
) -> None:
    """**Validates: Requirements 1.3, 7.1, 8.4, 8.6, 8.8, 9.11, 9.12, 12.1**"""
    res = compute_alerts(
        country, 0.0, 0.0, providers=build_registry(*providers), now=now, deadline_seconds=0.3
    )

    # Overall level is a plain int in 0..4.
    assert type(res.overall_level) is int
    assert 0 <= res.overall_level <= 4

    # One status per consulted provider (covers True or raised), none for False.
    expected_sources = sorted(
        p.name for p in providers if p.covers_result is not False
    )
    assert sorted(s.source for s in res.sources_status) == expected_sources
    for s in res.sources_status:
        assert isinstance(s.ok, bool)
        assert s.error is None or isinstance(s.error, str)

    # Every returned alert is strictly valid; estimated never above 3.
    for a in res.alerts:
        assert isinstance(a, HazardAlert)
        assert type(a.level) is int and 0 <= a.level <= 4
        assert isinstance(a.hazard, str) and a.hazard in VALID_HAZARD_SLUGS
        assert a.kind in ("official", "estimated")
        assert isinstance(a.id, str) and isinstance(a.source, str)
        assert a.starts_at is None or isinstance(a.starts_at, str)
        if a.kind == "estimated":
            assert a.level <= 3

    # No duplicate (source, id).
    keys = [(a.source, a.id) for a in res.alerts]
    assert len(keys) == len(set(keys))

    # Never fakes calm.
    any_risk = any(a.level > 0 for a in res.alerts)
    if not any_risk and not res.sources_status:
        assert res.overall_level == 2
    if not any_risk and any(not s.ok for s in res.sources_status):
        assert res.overall_level == 2
    if not any_risk and res.sources_status and all(s.ok for s in res.sources_status):
        assert res.overall_level == 0
    if any_risk:
        assert res.overall_level == max(a.level for a in res.alerts)

    # JSON-serializable.
    json.dumps([dataclasses.asdict(a) for a in res.alerts])
    json.dumps([dataclasses.asdict(s) for s in res.sources_status])


# ---------------------------------------------------------------------------
# Property 5: validation and expiry keep exactly the Active_Alerts (task 5.8)
# ---------------------------------------------------------------------------

from datetime import timedelta  # noqa: E402


def _expected_valid(item: Any) -> bool:
    """Strict validity rules, written independently of the engine."""
    if not isinstance(item, HazardAlert):
        return False
    level = item.level
    return (
        isinstance(level, int)
        and not isinstance(level, bool)
        and 0 <= level <= 4
        and isinstance(item.hazard, str)
        and item.hazard in VALID_HAZARD_SLUGS
        and item.kind in ("official", "estimated")
        and isinstance(item.id, str)
        and isinstance(item.source, str)
        and (item.starts_at is None or isinstance(item.starts_at, str))
    )


def _independent_parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


# Feature: m4-alert-engine, Property 5: Validation and expiry keep exactly the Active_Alerts
@settings(max_examples=100, deadline=None)
@given(
    items=st.lists(
        st.one_of(valid_alert_strategy(), malformed_alert_strategy()), max_size=12
    )
)
def test_property_validate_alerts_partition(items: list[Any]) -> None:
    """**Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.11, 9.12**"""
    valid, status = engine.validate_alerts(items, "src")
    expected = [i for i in items if _expected_valid(i)]
    assert len(valid) == len(expected)
    assert all(a is b for a, b in zip(valid, expected))
    discarded = len(items) - len(expected)
    if discarded == 0:
        assert status is None
    else:
        assert status is not None
        assert status.ok is False
        assert status.source == "src"
        assert str(discarded) in (status.error or "")


# Feature: m4-alert-engine, Property 5: Validation and expiry keep exactly the Active_Alerts
@settings(max_examples=100, deadline=None)
@given(
    x=st.one_of(
        st.none(),
        st.integers(),
        st.text(),
        st.lists(st.integers()),
        st.dictionaries(st.text(), st.integers()),
        st.floats(),
        st.builds(object),
        valid_alert_strategy(),
        malformed_alert_strategy(),
    )
)
def test_property_is_malformed_never_raises(x: Any) -> None:
    """**Validates: Requirements 9.11, 9.12**"""
    out = engine._is_malformed(x)
    assert isinstance(out, bool)


@st.composite
def _expiry_case(draw: st.DrawFn) -> tuple[list[HazardAlert], datetime]:
    naive_now = draw(
        st.datetimes(
            min_value=datetime(2000, 1, 1), max_value=datetime(2100, 1, 1)
        )
    )
    now_is_aware = draw(st.booleans())
    now = naive_now.replace(tzinfo=timezone.utc) if now_is_aware else naive_now
    now_utc = naive_now.replace(tzinfo=timezone.utc)
    delta = st.timedeltas(
        min_value=timedelta(seconds=-10**6), max_value=timedelta(seconds=10**6)
    )
    offset = st.integers(min_value=-14 * 60, max_value=14 * 60).map(
        lambda m: timezone(timedelta(minutes=m))
    )
    ends_at = st.one_of(
        st.none(),
        delta.map(lambda d: (now_utc + d).replace(tzinfo=None).isoformat() + "Z"),
        delta.map(lambda d: (now_utc + d).replace(tzinfo=None).isoformat()),
        st.tuples(delta, offset).map(
            lambda t: (now_utc + t[0]).astimezone(t[1]).isoformat()
        ),
        st.just(now_utc.replace(tzinfo=None).isoformat() + "Z"),  # exactly equal
        st.just(""),
        st.just("garbage"),
        st.integers(),
        st.floats(),
        st.lists(st.integers(), max_size=2),
    )
    alerts = draw(
        st.lists(
            _valid_alert_with(ends_at=ends_at),
            max_size=10,
        )
    )
    return alerts, now


# Feature: m4-alert-engine, Property 5: Validation and expiry keep exactly the Active_Alerts
@settings(max_examples=100, deadline=None)
@given(case=_expiry_case())
def test_property_drop_expired_keeps_exactly_active(
    case: tuple[list[HazardAlert], datetime],
) -> None:
    """**Validates: Requirements 9.7, 9.8, 9.9, 9.13, 9.14**"""
    alerts, now = case
    now_aware = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    expected = []
    for a in alerts:
        ends = _independent_parse(a.ends_at)
        if ends is not None and ends < now_aware:
            continue
        expected.append(a)
    kept = engine.drop_expired(alerts, now)
    assert len(kept) == len(expected)
    assert all(k is e for k, e in zip(kept, expected))


# Feature: m4-alert-engine, Property 5: Validation and expiry keep exactly the Active_Alerts
@settings(max_examples=100, deadline=None)
@given(
    x=st.one_of(
        st.none(),
        st.text(),
        st.integers(),
        st.floats(),
        st.datetimes().map(lambda d: d.isoformat()),
        st.datetimes().map(lambda d: d.isoformat() + "Z"),
    )
)
def test_property_parse_utc(x: Any) -> None:
    """**Validates: Requirements 9.8, 9.9, 9.13, 9.14**"""
    parsed = engine._parse_utc(x)
    assert parsed is None or (
        isinstance(parsed, datetime) and parsed.tzinfo is not None
    )
    if isinstance(x, str) and _independent_parse(x) is not None and x:
        assert parsed is not None


# ---------------------------------------------------------------------------
# 11. Property tests (task 5.9): sources_status and missing data
# ---------------------------------------------------------------------------

_P6_COVERS = [True, True, False, ValueError("x")]
_P6_KINDS = ["ok_empty", "ok_valid", "failed", "failed_partial", "ok_malformed", "raises", "none"]


def _p6_level_zero_alert() -> st.SearchStrategy[HazardAlert]:
    return st.integers(0, 10_000).map(lambda n: make_alert(id=f"z{n}", level=0, source="fake"))


@st.composite
def _p6_providers(draw: st.DrawFn, alert_strategy: Any = None) -> list[FakeProvider]:
    """0..8 providers with unique names and scripted covers/fetch outcomes.

    Each fake gets an attribute ``expect`` in {"ok", "failed", None} describing the
    status the engine must report for it, computed here independently of the engine.
    """
    if alert_strategy is None:
        alert_strategy = _p4_valid_alert()
    count = draw(st.integers(0, 8))
    providers: list[FakeProvider] = []
    for i in range(count):
        name = f"prov{i}"
        covers = draw(st.sampled_from(_P6_COVERS))
        kind = draw(st.sampled_from(_P6_KINDS))
        malformed = False
        fetch: Any
        if kind == "ok_empty":
            fetch = result(name)
        elif kind == "ok_valid":
            fetch = result(name, draw(st.lists(alert_strategy, max_size=4)))
        elif kind == "failed":
            fetch = result(name, ok=False, error="down")
        elif kind == "failed_partial":
            fetch = result(name, draw(st.lists(alert_strategy, max_size=4)), ok=False, error="partial")
        elif kind == "ok_malformed":
            good = draw(st.lists(alert_strategy, max_size=3))
            bad = draw(st.lists(malformed_alert_strategy(), min_size=1, max_size=3))
            fetch = ProviderResult(source=name, ok=True, alerts=good + bad, error=None)
            malformed = True
        elif kind == "raises":
            fetch = RuntimeError("fetch boom")
        else:
            fetch = None
        p = FakeProvider(name=name, covers_result=covers, fetch_result=fetch)
        # Expected status computed in the test, never read back from the engine.
        if covers is False:
            p.expect = None  # type: ignore[attr-defined]
        elif isinstance(covers, Exception) or kind in ("failed", "failed_partial", "raises", "none") or malformed:
            p.expect = "failed"  # type: ignore[attr-defined]
        else:
            p.expect = "ok"  # type: ignore[attr-defined]
        providers.append(p)
    return providers


# Feature: m4-alert-engine, Property 6: Every consulted provider appears exactly once in sources_status
@settings(max_examples=100, deadline=None)
@given(providers=_p6_providers())
def test_property_sources_status_exactly_once_per_consulted_provider(
    providers: list[FakeProvider],
) -> None:
    """**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8**"""
    engine.clear_response_cache()
    res = engine.compute_alerts(
        "PE", -16.4, -71.5, providers={p.name: p for p in providers}, deadline_seconds=0.5
    )

    names = [s.source for s in res.sources_status]
    assert sorted(names) == sorted(p.name for p in providers if p.covers_result is not False)
    assert "recommendations" not in names and "emergency_numbers" not in names

    by_name = {s.source: s for s in res.sources_status}
    for p in providers:
        if p.expect is None:  # type: ignore[attr-defined]
            assert p.name not in by_name
            assert p.fetch_calls == 0
            continue
        status = by_name[p.name]
        if isinstance(p.covers_result, Exception):
            assert p.fetch_calls == 0
            assert status.ok is False
            assert isinstance(status.error, str) and status.error
        elif p.expect == "ok":  # type: ignore[attr-defined]
            assert status.ok is True and status.error is None
        else:
            assert status.ok is False


# Feature: m4-alert-engine, Property 7: Missing data never gives level 0
@settings(max_examples=100, deadline=None)
@given(providers=_p6_providers(alert_strategy=_p6_level_zero_alert()))
def test_property_7_missing_data_never_gives_level_zero(providers: list[FakeProvider]) -> None:
    """**Validates: Requirements 12.8, 12.9, 17.14, 17.15**"""
    engine.clear_response_cache()
    res = engine.compute_alerts(
        "PE", -16.4, -71.5, providers={p.name: p for p in providers}, deadline_seconds=0.5
    )

    consulted = [p for p in providers if p.covers_result is not False]
    missing = (
        not consulted
        or any(p.expect == "failed" for p in consulted)  # type: ignore[attr-defined]
    )
    no_risk = not any(a.level > 0 for a in res.alerts)

    if missing and no_risk:
        assert res.overall_level == 2
    if missing:
        assert res.overall_level != 0
    if res.overall_level == 0:
        assert consulted
        assert all(s.ok for s in res.sources_status)
        assert no_risk


# ---------------------------------------------------------------------------
# 11. M5b: priority order, refresh, current weather, new response fields
# ---------------------------------------------------------------------------

_T0 = datetime(2026, 11, 29, 6, 0, 0, tzinfo=timezone.utc)


def _iso(delta_hours: float) -> str:
    return (_T0 + timedelta(hours=delta_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ids(alerts: list[HazardAlert]) -> list[str]:
    return [a.id for a in alerts]


class TestPriorityOrder:
    def test_level_beats_everything(self) -> None:
        low = make_alert(id="low", level=2, kind="official", probability_percent=99.0,
                         starts_at=_iso(-1))
        high = make_alert(id="high", level=3, kind="estimated", starts_at=None)
        assert _ids(engine.sort_alerts([low, high], _T0)) == ["high", "low"]

    def test_official_before_estimated_at_same_level(self) -> None:
        est = make_alert(id="est", level=2, kind="estimated", probability_percent=90.0)
        off = make_alert(id="off", level=2, kind="official")
        assert _ids(engine.sort_alerts([est, off], _T0)) == ["off", "est"]

    def test_known_probability_before_unknown_and_higher_first(self) -> None:
        unknown = make_alert(id="unk", level=2, kind="estimated", starts_at=_iso(-1))
        p20 = make_alert(id="p20", level=2, kind="estimated", probability_percent=20.0,
                         starts_at=_iso(5))
        p80 = make_alert(id="p80", level=2, kind="estimated", probability_percent=80.0,
                         starts_at=_iso(9))
        zero = make_alert(id="p0", level=2, kind="estimated", probability_percent=0.0,
                          starts_at=_iso(9))
        out = engine.sort_alerts([unknown, p20, zero, p80], _T0)
        assert _ids(out) == ["p80", "p20", "p0", "unk"]

    def test_invalid_probability_counts_as_unknown(self) -> None:
        bad = make_alert(id="bad", level=2, kind="estimated", probability_percent=float("nan"))
        big = make_alert(id="big", level=2, kind="estimated", probability_percent=250.0)
        ok = make_alert(id="ok", level=2, kind="estimated", probability_percent=1.0)
        assert _ids(engine.sort_alerts([bad, big, ok], _T0))[0] == "ok"

    def test_proximity_active_then_soonest_then_unknown_last(self) -> None:
        active = make_alert(id="active", starts_at=_iso(-2), ends_at=_iso(3))
        active_open = make_alert(id="active_open", starts_at=_iso(-5), ends_at=None)
        soon = make_alert(id="soon", starts_at=_iso(1))
        later = make_alert(id="later", starts_at=_iso(10))
        unknown = make_alert(id="unknown", starts_at=None)
        ended = make_alert(id="ended", starts_at=_iso(-9), ends_at=_iso(-8))
        out = engine.sort_alerts([unknown, later, ended, soon, active_open, active], _T0)
        ids = _ids(out)
        assert set(ids[:2]) == {"active", "active_open"}
        assert ids[2:4] == ["soon", "later"]
        assert set(ids[4:]) == {"unknown", "ended"}

    def test_none_starts_at_is_accepted_and_sorted_last_among_ties(self) -> None:
        a = make_alert(id="a", starts_at=None)
        b = make_alert(id="b", starts_at=_iso(2))
        out = engine.sort_alerts([a, b], _T0)
        assert _ids(out) == ["b", "a"]
        valid, status = engine.validate_alerts([a, b], "fake")
        assert status is None and len(valid) == 2

    def test_non_none_non_str_starts_at_is_still_malformed(self) -> None:
        assert engine._is_malformed(make_alert(starts_at=123)) is True
        assert engine._is_malformed(make_alert(starts_at=None)) is False

    def test_tie_breakers_are_deterministic(self) -> None:
        x = make_alert(id="b", source="nws", starts_at=_iso(2))
        y = make_alert(id="a", source="nws", starts_at=_iso(2))
        z = make_alert(id="a", source="gdacs", starts_at=_iso(2))
        assert _ids(engine.sort_alerts([x, y, z], _T0)) == ["a", "a", "b"]
        assert engine.sort_alerts([x, y, z], _T0) == engine.sort_alerts([z, y, x], _T0)

    def test_compute_alerts_sorts_with_now_and_keeps_overall_level_as_max(self) -> None:
        a = make_alert(id="a", level=1, kind="official", starts_at=None)
        b = make_alert(id="b", level=3, kind="estimated", probability_percent=5.0,
                       starts_at=_iso(1))
        c_ = make_alert(id="c", level=3, kind="official", starts_at=None)
        fake = FakeProvider(name="fake", fetch_result=result("fake", [a, b, c_]))
        res = compute_alerts("ES", 0.0, 0.0, providers={"fake": fake}, now=_T0)
        assert _ids(res.alerts) == ["c", "b", "a"]
        assert res.overall_level == 3   # probability never changes the level


class RefreshProvider:
    """Provider whose fetch_alerts accepts ``refresh`` and records it."""

    def __init__(self, name: str = "refreshing") -> None:
        self.name = name
        self.calls: list[bool] = []

    def covers(self, country_code: str) -> bool:
        return True

    def fetch_alerts(self, lat: float, lon: float, refresh: bool = False) -> ProviderResult:
        self.calls.append(refresh)
        return result(self.name)


class KwargsProvider:
    def __init__(self) -> None:
        self.name = "kw"
        self.kwargs: list[dict] = []

    def covers(self, country_code: str) -> bool:
        return True

    def fetch_alerts(self, lat: float, lon: float, **kwargs: Any) -> ProviderResult:
        self.kwargs.append(kwargs)
        return result(self.name)


class TestRefreshPropagation:
    def test_refresh_true_reaches_providers_that_accept_it(self) -> None:
        prov = RefreshProvider()
        compute_alerts("ES", 0.0, 0.0, providers={"refreshing": prov}, refresh=True)
        assert prov.calls == [True]

    def test_default_does_not_pass_refresh(self) -> None:
        prov = KwargsProvider()
        compute_alerts("ES", 0.0, 0.0, providers={"kw": prov})
        assert prov.kwargs == [{}]

    def test_refresh_true_with_var_keyword_signature(self) -> None:
        prov = KwargsProvider()
        compute_alerts("ES", 0.0, 0.0, providers={"kw": prov}, refresh=True)
        assert prov.kwargs == [{"refresh": True}]

    def test_provider_without_refresh_parameter_is_called_plainly(self) -> None:
        fake = FakeProvider(name="old", fetch_result=result("old"))
        res = compute_alerts("ES", 0.0, 0.0, providers={"old": fake}, refresh=True)
        assert fake.fetch_calls == 1
        assert res.sources_status[0].ok is True

    def test_accepts_refresh_helper(self) -> None:
        assert engine._accepts_refresh(RefreshProvider().fetch_alerts) is True
        assert engine._accepts_refresh(FakeProvider(name="x").fetch_alerts) is False
        assert engine._accepts_refresh(42) is False


class WeatherProvider:
    def __init__(self, name: str, reply: Any) -> None:
        self.name = name
        self.reply = reply
        self.calls: list[tuple] = []

    def covers(self, country_code: str) -> bool:
        return True

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult:
        return result(self.name)

    def fetch_current_weather(self, lat: float, lon: float, refresh: bool = False) -> Any:
        self.calls.append((lat, lon, refresh))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class TestGetCurrentWeather:
    OK = CurrentWeather(status="ok", source="b", temperature_c=18.0)

    def test_first_ok_provider_wins(self) -> None:
        a = WeatherProvider("a", CurrentWeather(status="unavailable", source="a", error="down"))
        b = WeatherProvider("b", self.OK)
        c_ = WeatherProvider("c", CurrentWeather(status="ok", source="c", temperature_c=1.0))
        out = engine.get_current_weather(1.0, 2.0, providers={"a": a, "b": b, "c": c_})
        assert out is self.OK
        assert c_.calls == []

    def test_exception_and_bad_type_fall_back(self) -> None:
        a = WeatherProvider("a", RuntimeError("boom"))
        b = WeatherProvider("b", {"not": "a CurrentWeather"})
        c_ = WeatherProvider("c", self.OK)
        out = engine.get_current_weather(1.0, 2.0, providers={"a": a, "b": b, "c": c_})
        assert out is self.OK

    def test_all_failing_gives_unavailable_with_error_and_never_raises(self) -> None:
        a = WeatherProvider("a", RuntimeError("boom"))
        b = WeatherProvider("b", CurrentWeather(status="unavailable", source="b", error="no temp"))
        out = engine.get_current_weather(1.0, 2.0, providers={"a": a, "b": b})
        assert out.status == "unavailable"
        assert out.temperature_c is None
        assert "boom" in out.error and "no temp" in out.error

    def test_no_provider_with_weather_support(self) -> None:
        out = engine.get_current_weather(
            1.0, 2.0, providers={"x": FakeProvider(name="x", fetch_result=result("x"))}
        )
        assert out.status == "unavailable" and out.error

    def test_registry_failure_never_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(providers: Any = None) -> Any:
            raise RuntimeError("registry down")

        monkeypatch.setattr(engine, "get_registry", boom)
        out = engine.get_current_weather(1.0, 2.0)
        assert out.status == "unavailable"

    def test_refresh_is_passed_only_when_requested(self) -> None:
        a = WeatherProvider("a", self.OK)
        engine.get_current_weather(1.0, 2.0, providers={"a": a})
        engine.get_current_weather(1.0, 2.0, providers={"a": a}, refresh=True)
        assert [call[2] for call in a.calls] == [False, True]

    def test_weather_failure_never_lowers_overall_level(self) -> None:
        high = make_alert(id="h", level=3, kind="official")
        fake = FakeProvider(name="fake", fetch_result=result("fake", [high]))
        res = compute_alerts("ES", 0.0, 0.0, providers={"fake": fake})
        weather = engine.get_current_weather(0.0, 0.0, providers={"fake": fake})
        assert weather.status == "unavailable"
        assert res.overall_level == 3


class TestRiskViewM5b:
    def test_response_has_current_weather_and_new_alert_fields(self) -> None:
        est = make_alert(
            id="e1", hazard="lluvia_intensa", level=2, kind="estimated", source="open_meteo",
            starts_at=None, probability_percent=40.0, probability_basis="precipitation",
            intensity="high", scope="area", resolution_km=11.0,
            peak_starts_at="2026-11-29T05:00:00Z", peak_ends_at="2026-11-29T06:00:00Z",
        )
        fakes = coverage_fakes(
            open_meteo=FakeProvider(name="open_meteo", fetch_result=result("open_meteo", [est]))
        )
        with _risk_env(fakes) as env:
            body = _get().json()
        assert body["current_weather"]["status"] == "ok"
        assert body["current_weather"]["temperature_c"] == 21.5
        alert = body["alerts"][0]
        assert alert["starts_at"] is None
        assert alert["probability_percent"] == 40.0
        assert alert["probability_basis"] == "precipitation"
        assert alert["intensity"] == "high" and alert["scope"] == "area"
        assert alert["resolution_km"] == 11.0 and alert["distance_km"] is None
        assert alert["issued_at"] is None and alert["issued_precision"] is None
        assert alert["peak_starts_at"] == "2026-11-29T05:00:00Z"
        env.weather.assert_called_once()

    def test_unavailable_weather_is_explicit_and_keeps_level(self) -> None:
        unavailable = CurrentWeather(status="unavailable", source="open_meteo", error="down")
        with _risk_env(_risk_fakes_with_alerts(), current_weather=unavailable):
            body = _get().json()
        assert body["current_weather"]["status"] == "unavailable"
        assert body["current_weather"]["error"] == "down"
        assert body["current_weather"]["temperature_c"] is None
        assert body["overall_level"] == 3

    @pytest.mark.parametrize("value, expected", [("true", True), ("TRUE", True),
                                                 ("false", False), ("False", False)])
    def test_refresh_param_is_parsed(self, value: str, expected: bool) -> None:
        with _risk_env() as env:
            resp = _get({"lat": "40", "lon": "-3", "refresh": value})
        assert resp.status_code == 200
        assert env.get_cached.call_args.kwargs["refresh"] is expected
        assert env.compute.call_args.kwargs["refresh"] is expected

    def test_refresh_absent_defaults_to_false(self) -> None:
        with _risk_env() as env:
            _get()
        assert env.get_cached.call_args.kwargs["refresh"] is False
        assert env.compute.call_args.kwargs["refresh"] is False

    @pytest.mark.parametrize("value", ["1", "yes", "", "maybe", "tru"])
    def test_invalid_refresh_gives_400(self, value: str) -> None:
        with _risk_env() as env:
            resp = _get({"lat": "40", "lon": "-3", "refresh": value})
        assert resp.status_code == 400
        assert "refresh" in resp.json()["error"]
        env.resolve.assert_not_called()

    def test_refresh_still_stores_the_new_response(self) -> None:
        with _risk_env() as env:
            _get({"lat": "40", "lon": "-3", "refresh": "true"})
        env.set_cached.assert_called_once()

    def test_updated_at_is_response_time(self) -> None:
        est = make_alert(id="e", kind="estimated", source="open_meteo", starts_at=_iso(5))
        fakes = coverage_fakes(
            open_meteo=FakeProvider(name="open_meteo", fetch_result=result("open_meteo", [est]))
        )
        with _risk_env(fakes):
            body = _get().json()
        assert body["updated_at"] != body["alerts"][0]["starts_at"]
        assert body["updated_at"][:4] == str(datetime.now(timezone.utc).year)


# ---------------------------------------------------------------------------
# 12. M5b property tests
# ---------------------------------------------------------------------------

# Feature: m5b-weather-home, Property: sorting is deterministic and idempotent
@settings(max_examples=150, deadline=None)
@given(data=st.data(), x=_dedupe_input_strategy())
def test_property_sort_deterministic_idempotent_permutation_invariant(
    data: st.DataObject, x: list[HazardAlert]
) -> None:
    y = data.draw(st.permutations(x))
    once = engine.sort_alerts(x, _NOW)
    assert engine.sort_alerts(y, _NOW) == once
    assert engine.sort_alerts(once, _NOW) == once
    assert sorted(map(engine._total_key, once)) == sorted(map(engine._total_key, x))


# Feature: m5b-weather-home, Property: hazards.md invariants hold end to end
@settings(max_examples=100, deadline=None)
@given(alerts=st.lists(valid_alert_strategy(), max_size=10), ok=st.booleans())
def test_property_pipeline_invariants_with_new_fields(
    alerts: list[HazardAlert], ok: bool
) -> None:
    fake = FakeProvider(
        name="fake",
        fetch_result=ProviderResult(
            source="fake", ok=ok, alerts=list(alerts), error=None if ok else "err"
        ),
    )
    res = compute_alerts("ES", 0.0, 0.0, providers={"fake": fake}, now=_NOW)
    levels = [a.level for a in res.alerts]
    assert all(type(lv) is int and 0 <= lv <= 4 for lv in levels)
    for a in res.alerts:
        if a.kind == "estimated":
            assert a.level <= 3
    top = max(levels, default=0)
    if top > 0:
        assert res.overall_level == top             # max of active alerts
    elif not ok:
        assert res.overall_level >= 2               # missing data never lowers risk
    else:
        assert res.overall_level == 0
    assert levels == sorted(levels, reverse=True)   # level is the first sort criterion
    again = engine.sort_alerts(res.alerts, _NOW)
    assert again == res.alerts                      # idempotent
    assert engine.dedupe(engine.dedupe(res.alerts)) == engine.dedupe(res.alerts)

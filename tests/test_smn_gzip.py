"""Regression: SMN serves raw gzip without Content-Encoding."""
from __future__ import annotations

import gzip
import json
import os
from unittest.mock import MagicMock, patch

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "smn_national.json")
GUADALAJARA = (20.67, -103.35)


def _fixture() -> list:
    with open(FIXTURE, encoding="utf-8") as fh:
        return json.load(fh)


def _raw_response(body: bytes) -> MagicMock:
    mock = MagicMock()
    mock.status_code = 200
    mock.content = body
    mock.raise_for_status.return_value = None
    # Like real httpx without Content-Encoding: .json() would not decompress.
    mock.json.side_effect = UnicodeDecodeError("utf-8", b"\x8b", 0, 1, "invalid start byte")
    return mock


def _provider():
    from integrations.weather_providers.smn import SMNProvider

    p = SMNProvider()
    p._cache._store.clear()
    p._national_cache._store.clear()
    return p


def _fetch(body: bytes):
    with patch("httpx.get", return_value=_raw_response(body)):
        return _provider().fetch_alerts(*GUADALAJARA)


def _plain() -> bytes:
    return json.dumps(_fixture()).encode("utf-8")


def test_gzip_body_gives_same_alerts_as_plain_body():
    plain = _fetch(_plain())
    zipped = _fetch(gzip.compress(_plain()))
    assert zipped.ok is True
    assert plain.ok is True
    assert zipped.alerts
    assert [(a.hazard, a.level) for a in zipped.alerts] == [
        (a.hazard, a.level) for a in plain.alerts
    ]


def test_plain_json_body_still_works():
    result = _fetch(_plain())
    assert result.ok is True
    assert any(a.hazard == "lluvia_intensa" for a in result.alerts)


def test_gzip_latin1_body_with_accented_name_parses():
    data = _fixture()
    data[0]["nmun"] = "Tlajomulco de Zúñiga"
    body = gzip.compress(json.dumps(data, ensure_ascii=False).encode("latin-1"))
    result = _fetch(body)
    assert result.ok is True
    assert result.error is None


def test_corrupt_gzip_body_returns_ok_false_without_raising():
    body = b"\x1f\x8b\x08\x08" + b"not really gzip data"
    result = _fetch(body)
    assert result.ok is False
    assert result.alerts == []
    assert result.error

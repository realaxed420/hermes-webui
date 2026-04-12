"""Sprint 34 Tests: Codex-style rate limits endpoint and parser."""

import json
import pathlib
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).parent))

BASE = "http://127.0.0.1:8788"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=15) as r:
        return json.loads(r.read()), r.status


SAMPLE_HEADERS = {
    "x-codex-plan-type": "plus",
    "x-codex-active-limit": "premium",
    "x-codex-primary-window-minutes": "300",
    "x-codex-primary-used-percent": "59",
    "x-codex-primary-reset-after-seconds": "7586",
    "x-codex-primary-reset-at": "1775868991",
    "x-codex-secondary-window-minutes": "10080",
    "x-codex-secondary-used-percent": "9",
    "x-codex-secondary-reset-after-seconds": "594386",
    "x-codex-secondary-reset-at": "1776455791",
}


def test_parse_codex_headers_normalizes_primary_and_weekly_windows():
    from api.rate_limits_api import _parse_codex_headers

    parsed = _parse_codex_headers(SAMPLE_HEADERS, provider="openai-codex", model="gpt-5.4")
    assert parsed is not None
    assert parsed["available"] is True
    assert parsed["provider"] == "openai-codex"
    assert parsed["model"] == "gpt-5.4"
    assert parsed["plan_type"] == "plus"
    assert parsed["active_limit"] == "premium"

    primary = parsed["primary"]
    secondary = parsed["secondary"]
    assert primary["window_minutes"] == 300
    assert primary["window_label"] == "5 hours"
    assert primary["window_short"] == "5h"
    assert primary["used_percent"] == 59.0
    assert primary["remaining_percent"] == 41.0
    assert primary["reset_at"] == 1775868991

    assert secondary["window_minutes"] == 10080
    assert secondary["window_label"] == "7 days"
    assert secondary["window_short"] == "weekly"
    assert secondary["used_percent"] == 9.0
    assert secondary["remaining_percent"] == 91.0
    assert secondary["reset_at"] == 1776455791


def test_parse_codex_headers_returns_none_without_codex_headers():
    from api.rate_limits_api import _parse_codex_headers

    assert _parse_codex_headers({"content-type": "application/json"}, provider="openai-codex", model="gpt-5.4") is None


def test_get_rate_limits_degrades_gracefully_when_provider_is_not_codex(monkeypatch):
    from api.rate_limits_api import get_rate_limits

    monkeypatch.setattr('api.rate_limits_api._resolve_model_and_provider', lambda session_id, model_hint: ('claude-sonnet-4.6', 'anthropic'))
    data = get_rate_limits(model_hint="anthropic/claude-sonnet-4.6", force=True)
    assert data["available"] is False
    assert data["supported"] is False
    assert data["provider"] == "anthropic"
    assert "Codex" in data.get("message", "")


def test_resolve_model_and_provider_assumes_codex_for_bare_gpt_models_when_credentials_exist(monkeypatch):
    from api.rate_limits_api import _resolve_model_and_provider

    monkeypatch.setattr('api.rate_limits_api.resolve_model_provider', lambda model: (model, None, None))
    monkeypatch.setattr('api.rate_limits_api._codex_credentials_available', lambda: True)
    monkeypatch.setattr('api.rate_limits_api._looks_like_codex_model', lambda model: True)

    model, provider = _resolve_model_and_provider(session_id=None, model_hint='gpt-5.4')
    assert model == 'gpt-5.4'
    assert provider == 'openai-codex'

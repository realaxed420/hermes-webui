"""Sprint 33 Tests: usage dashboard insights bridge."""


def test_insights_bridge_returns_unavailable_when_state_db_missing(monkeypatch, tmp_path):
    from api.insights_api import get_insights_report

    monkeypatch.setattr('api.insights_api._get_hermes_home', lambda: tmp_path / 'hermes-empty')
    payload = get_insights_report(days=30, source=None)
    assert payload["available"] is False
    assert "state.db" in payload["error"]

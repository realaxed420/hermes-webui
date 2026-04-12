"""
Hermes Web UI -- Usage dashboard / insights bridge.

Reads Hermes Agent's state.db and reuses the agent's InsightsEngine so the
WebUI can expose a dashboard-style JSON API.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _get_hermes_home() -> Path:
    try:
        from api.profiles import get_active_hermes_home
        return Path(get_active_hermes_home()).expanduser().resolve()
    except Exception:
        return Path(os.getenv('HERMES_HOME', str(Path.home() / '.hermes'))).expanduser().resolve()


def _ensure_agent_on_syspath(agent_dir: Path) -> None:
    if agent_dir and agent_dir.exists() and str(agent_dir) not in sys.path:
        sys.path.append(str(agent_dir))


def get_insights_report(days: int = 30, source: str | None = None) -> dict:
    """Return a JSON-serializable usage report for the active Hermes profile."""
    hermes_home = _get_hermes_home()
    agent_dir = Path(os.getenv('HERMES_WEBUI_AGENT_DIR', str(hermes_home / 'hermes-agent'))).expanduser().resolve()
    state_db = hermes_home / 'state.db'

    if not state_db.exists():
        return {
            'available': False,
            'error': 'state.db not found for the active Hermes profile yet.',
            'days': days,
            'source_filter': source,
        }

    try:
        _ensure_agent_on_syspath(agent_dir)
        from hermes_state import SessionDB
        from agent.insights import InsightsEngine
    except Exception as e:
        return {
            'available': False,
            'error': f'Insights engine unavailable: {e}',
            'days': days,
            'source_filter': source,
        }

    db = None
    try:
        db = SessionDB(state_db)
        report = InsightsEngine(db).generate(days=days, source=source)
        return {
            'available': True,
            'report': report,
            'sources': [p.get('platform') for p in report.get('platforms', []) if p.get('platform')],
        }
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass

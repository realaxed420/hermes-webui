"""Codex-style rate limits API for Hermes Web UI."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Mapping, Optional

from api.config import _AGENT_DIR, resolve_model_provider

_CACHE = {
    'data': None,
    'checked_at': 0.0,
}
_CACHE_TTL_SECONDS = 300


def _ensure_agent_on_syspath() -> None:
    agent_dir = Path(_AGENT_DIR).expanduser().resolve() if _AGENT_DIR else None
    if agent_dir and agent_dir.exists() and str(agent_dir) not in sys.path:
        sys.path.append(str(agent_dir))


def _window_label(minutes: int) -> tuple[str, str]:
    if minutes == 300:
        return '5 hours', '5h'
    if minutes == 10080:
        return '7 days', 'weekly'
    if minutes % 1440 == 0:
        days = minutes // 1440
        return f'{days} days', f'{days}d'
    if minutes % 60 == 0:
        hours = minutes // 60
        return f'{hours} hours', f'{hours}h'
    return f'{minutes} minutes', f'{minutes}m'


def _safe_float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _parse_codex_headers(headers: Mapping[str, str], provider: str, model: str) -> Optional[dict]:
    lowered = {str(k).lower(): str(v) for k, v in headers.items()}
    if 'x-codex-primary-window-minutes' not in lowered:
        return None

    def _window(prefix: str) -> dict:
        minutes = _safe_int(lowered.get(f'x-codex-{prefix}-window-minutes'))
        used_percent = max(0.0, min(100.0, _safe_float(lowered.get(f'x-codex-{prefix}-used-percent'))))
        remaining_percent = max(0.0, min(100.0, round(100.0 - used_percent, 1)))
        reset_after = _safe_float(lowered.get(f'x-codex-{prefix}-reset-after-seconds'))
        reset_at = _safe_int(lowered.get(f'x-codex-{prefix}-reset-at'))
        label, short = _window_label(minutes)
        return {
            'window_minutes': minutes,
            'window_label': label,
            'window_short': short,
            'used_percent': round(used_percent, 1),
            'remaining_percent': remaining_percent,
            'reset_after_seconds': reset_after,
            'reset_at': reset_at,
        }

    return {
        'available': True,
        'supported': True,
        'provider': provider,
        'model': model,
        'plan_type': lowered.get('x-codex-plan-type', ''),
        'active_limit': lowered.get('x-codex-active-limit', ''),
        'credits_balance': lowered.get('x-codex-credits-balance', ''),
        'credits_has_credits': lowered.get('x-codex-credits-has-credits', ''),
        'credits_unlimited': lowered.get('x-codex-credits-unlimited', ''),
        'primary_over_secondary_limit_percent': _safe_float(lowered.get('x-codex-primary-over-secondary-limit-percent')),
        'primary': _window('primary'),
        'secondary': _window('secondary'),
        'captured_at': time.time(),
    }


def _looks_like_codex_model(model: str) -> bool:
    model = (model or '').strip().lower()
    if not model:
        return False
    bare = model.split('/', 1)[-1]
    return bare.startswith(('gpt-', 'o1', 'o3', 'o4', 'codex-'))


def _codex_credentials_available() -> bool:
    _ensure_agent_on_syspath()
    try:
        from hermes_cli.auth import resolve_codex_runtime_credentials
        creds = resolve_codex_runtime_credentials()
        return bool(creds.get('api_key') and creds.get('base_url'))
    except Exception:
        return False


def _resolve_model_and_provider(session_id: str | None, model_hint: str | None) -> tuple[str, str | None]:
    model = model_hint or ''
    if not model and session_id:
        try:
            from api.models import get_session
            model = getattr(get_session(session_id), 'model', '') or ''
        except Exception:
            model = ''
    if not model:
        try:
            from api.config import load_settings
            model = (load_settings().get('default_model') or '').strip()
        except Exception:
            model = ''
    if not model:
        model = 'gpt-5.4'

    _, provider, _ = resolve_model_provider(model)
    provider = (provider or '').strip().lower() or None
    if provider is None and _looks_like_codex_model(model) and _codex_credentials_available():
        provider = 'openai-codex'
    return model, provider


def _probe_codex_headers(model: str) -> dict:
    _ensure_agent_on_syspath()
    try:
        import httpx
        from hermes_cli.auth import resolve_codex_runtime_credentials
    except Exception as e:
        return {
            'available': False,
            'supported': True,
            'provider': 'openai-codex',
            'model': model,
            'message': f'Codex runtime dependencies unavailable: {e}',
        }

    try:
        creds = resolve_codex_runtime_credentials()
        url = creds['base_url'].rstrip('/') + '/responses'
        headers = {
            'Authorization': f"Bearer {creds['api_key']}",
            'Content-Type': 'application/json',
        }
        payload = {
            'model': model,
            'instructions': 'You are Hermes. Reply tersely.',
            'input': [{'role': 'user', 'content': 'Reply with exactly: ok'}],
            'store': False,
            'stream': True,
        }
        with httpx.stream('POST', url, headers=headers, json=payload, timeout=60) as resp:
            parsed = _parse_codex_headers(resp.headers, provider='openai-codex', model=model)
            if parsed is not None:
                return parsed
            detail = ''
            try:
                for idx, chunk in enumerate(resp.iter_text()):
                    detail += chunk
                    if idx >= 2 or len(detail) > 300:
                        break
            except Exception:
                pass
            return {
                'available': False,
                'supported': True,
                'provider': 'openai-codex',
                'model': model,
                'message': f'Codex responded without rate limit headers (status {resp.status_code}).',
                'error': detail[:300] if detail else '',
            }
    except Exception as e:
        return {
            'available': False,
            'supported': True,
            'provider': 'openai-codex',
            'model': model,
            'message': f'Failed to probe Codex rate limits: {e}',
        }


def get_rate_limits(session_id: str | None = None, model_hint: str | None = None, force: bool = False) -> dict:
    model, provider = _resolve_model_and_provider(session_id, model_hint)
    if provider != 'openai-codex':
        return {
            'available': False,
            'supported': False,
            'provider': provider or 'unknown',
            'model': model,
            'message': 'Codex-style 5-hour and weekly rate limits are only available for the OpenAI Codex provider right now.',
        }

    if not force and _CACHE['data'] and time.time() - _CACHE['checked_at'] < _CACHE_TTL_SECONDS:
        cached = dict(_CACHE['data'])
        cached['cached'] = True
        return cached

    data = _probe_codex_headers(model)
    _CACHE['data'] = data
    _CACHE['checked_at'] = time.time()
    data['cached'] = False
    return data

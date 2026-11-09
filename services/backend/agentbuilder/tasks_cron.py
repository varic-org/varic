"""Cron-trigger schedule arithmetic: is an active workflow due to fire now?

Lifted verbatim out of `tasks.py` (2026-08-22 file-size paydown). A LEAF — it
imports nothing from this package, so nothing here can cycle. `tasks.py`
re-exports every name, and `tick_workflow_schedules` still reads them as its
own globals, so a patch on `agentbuilder.tasks.<name>` reaches the call site.
"""

_DOW = {'Mon': 0, 'Tue': 1, 'Wed': 2, 'Thu': 3, 'Fri': 4, 'Sat': 5, 'Sun': 6}


def _cron_cfg(definition):
    """Return the cron trigger node's cfg, or None if this workflow isn't cron-triggered."""
    for n in definition.nodes:
        if n.get('type') == 'trigger':
            cfg = (n.get('config') or {}).get('cfg') or {}
            return cfg if cfg.get('trigger') == 'cron' else None
    return None


def _parse_time(s):
    try:
        hh, mm = (s or '09:00').split(':')
        return int(hh), int(mm)
    except Exception:
        return 9, 0


def _is_due(cfg, last, now):
    """True if a cron workflow is due to fire now, given when it last fired.
    `last` and `now` must be tz-aware in the same (local) zone."""
    freq = cfg.get('freq')
    if freq in ('5m', '15m', '30m'):
        return (now - last).total_seconds() >= int(freq[:-1]) * 60
    if freq == 'hourly':
        return (now - last).total_seconds() >= 3600
    # time-of-day frequencies: fire once, after today's scheduled minute
    hh, mm = _parse_time(cfg.get('time'))
    sched = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if now < sched or last >= sched:
        return False
    if freq == 'daily':
        return True
    if freq == 'weekday':
        return now.weekday() < 5
    if freq == 'weekly':
        return _DOW.get(cfg.get('dow', 'Mon'), 0) == now.weekday()
    if freq == 'monthly':
        return str(now.day) == str(cfg.get('dom', '1'))
    return False

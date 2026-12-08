"""The weekly quota pace (PLN1281): no new work while the subscription's week is used faster than the week passes.

The user's rule, per agent: the pace of now is the share of the 7-day window that already passed (the window starts at
resets_at - 7 days), in percent, and it grows with every hour. While used_percentage is above it, the agent starts no
new work (a new task, a new dev worker) and waits for the pace to catch up; what already runs, rework, review, QA, the
integrator of a delivery already made, the answer to the user and the runner go on. It keeps the tokens from draining
in the first days of the week.

- The reading is the statusline's, the same one api_channel reads (~/.cache/claude-rate-limits/<account>.latest.json,
  rate_limits.seven_day). A reading only grows inside its window, so an old one may be lower than the truth: past 2 h
  it counts with 2 more points.
- No reading, a broken file or a window that already turned: nothing is held (there is nothing to compare).
- Each agent has its own options, the "pace" block of its config: {"enabled": bool, "may_exceed": bool}. Absent =
  enabled true, may_exceed false. Planou's value (the employee's sheet, in the heartbeat answer) wins over the config:
  watch_core.planou keeps it and passes the options in force here.

Everything takes `home` and `now` so tests never read the real ~/.cache.
"""
import json, os, time

from . import api_channel

WEEK_S = api_channel.WEEK_S
STALE_S = 2 * 3600        # an older reading may be higher by now
MARGIN = 2                # points added to an old reading
DEFAULTS = {'enabled': True, 'may_exceed': False}
KEYS = tuple(DEFAULTS)
STATE = 'pace.json'       # in the instance's cache/planou: {"server": {...}, "warned": "<pair>"}


def settings(block=None):
    """The options of a "pace" block: absent keys take the defaults, a value that is not a boolean too."""
    block = block if isinstance(block, dict) else {}
    out = {k: block[k] if isinstance(block.get(k), bool) else DEFAULTS[k] for k in KEYS}
    if not out['enabled']: out['may_exceed'] = False      # the permission only means something with the gate on
    return out


def server(root):
    """The options Planou last answered for the instance in `root` (cache/planou/pace.json, written by
    watch_core.planou from the heartbeat answer), None when it never did."""
    try:
        with open(os.path.join(root or '', 'cache', 'planou', STATE)) as f:
            got = json.load(f).get('server')
    except (OSError, TypeError, ValueError, AttributeError):
        return None
    return settings(got) if isinstance(got, dict) and all(isinstance(got.get(k), bool) for k in KEYS) else None


def in_force(root, block=None):
    """The options in force for the instance in `root`, whose config has the "pace" block `block`: Planou's when it
    ever answered them (the employee's sheet wins), else the config's, else the defaults."""
    return server(root) or settings(block)


def problems(block):
    """What is wrong in a config's "pace" block, as texts for the validation ([] when it is fine)."""
    if not isinstance(block, dict): return ['"pace" precisa ser um objeto {"enabled": true|false, "may_exceed": true|false}']
    out = [f'"pace.{k}": {block[k]!r} (true ou false)' for k in KEYS if k in block and not isinstance(block[k], bool)]
    extra = sorted(k for k in block if k not in KEYS and not str(k).startswith('_'))
    if extra: out.append('"pace": chave desconhecida ' + ', '.join(extra) + ' (as chaves sao "enabled" e "may_exceed")')
    return out


def status(home=None, now=None, key=None):
    """The pace of now against the reading: {'used', 'pace', 'above', 'until', 'stale', 'captured_at'}, or None when
    there is no usable reading. `used` is the reading as it is; `above` already counts the margin of an old reading;
    `until` is when the pace reaches what was used (with the margin), never past the turn of the window."""
    now = time.time() if now is None else now
    try:
        r = api_channel.read(home, key, now)
    except Exception:
        return None
    if not r or r['turned']: return None
    resets = r['resets_at']
    start = resets - WEEK_S
    pace = min(100.0, max(0.0, (now - start) / WEEK_S * 100))
    cap = r['captured_at']
    stale = cap is not None and now - cap > STALE_S
    counted = r['pct'] + (MARGIN if stale else 0)
    return {'used': r['pct'], 'pace': pace, 'above': counted > pace, 'stale': stale, 'captured_at': cap,
            'until': min(resets, start + min(counted, 100.0) / 100 * WEEK_S)}


def _pct(p):
    return f'{round(p, 1):g}%'


def message(s, now=None):
    """'acima do ritmo: X% usado, ritmo Y%, volta por volta de HH:MM' of a status that is above."""
    old = f' (leitura de {api_channel.when(s["captured_at"], now)}, com margem de {MARGIN} pontos)' if s['stale'] else ''
    return (f'acima do ritmo: {_pct(s["used"])} usado, ritmo {_pct(s["pace"])}, '
            f'volta por volta de {api_channel.when(s["until"], now)}{old}')


def verdict(opts=None, home=None, now=None, key=None):
    """The one answer: {'open': may new work start, 'holding': held by the pace, 'status': status() or None, 'line': the
    message when above (also when this agent may exceed, so it can still be said)}. Never raises."""
    now = time.time() if now is None else now
    opts = settings(opts)
    s = status(home, now, key)
    if s is None or not s['above']: return {'open': True, 'holding': False, 'status': s, 'line': None}
    holding = opts['enabled'] and not opts['may_exceed']
    return {'open': not holding, 'holding': holding, 'status': s, 'line': message(s, now)}


def brief(opts=None, home=None, now=None, key=None):
    """The pace for the CANAL line of the --brief: 'ritmo Y%' under it; above it the message, and whether this agent
    holds new work, may exceed or has the gate off. '' without a reading."""
    v = verdict(opts, home, now, key)
    s = v['status']
    if s is None: return ''
    if v['line'] is None: return f'ritmo {_pct(s["pace"])}'
    o = settings(opts)
    tail = ('nao abrir worker novo nem comecar tarefa nova' if v['holding'] else
            'este agente pode passar do ritmo' if o['enabled'] else 'ritmo desligado para este agente')
    return f'{v["line"]}: {tail}'


def report(opts=None, home=None, now=None, key=None):
    """The heartbeat's "pace" (what Planou shows on the employee's sheet), or None without a reading."""
    v = verdict(opts, home, now, key)
    s = v['status']
    if s is None: return None
    if not v['holding']: return {'holding': False}
    return {'holding': True, 'until': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(s['until'])),
            'used_pct': round(min(100.0, max(0.0, s['used'])), 1), 'pace_pct': round(s['pace'], 1)}


if __name__ == '__main__':   # the pace of now, with the default options
    print(brief() or 'sem leitura da cota')

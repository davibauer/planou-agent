"""Comparison of a benchmark round with its baseline (PLN1179): did the agent get worse?

Pure functions over the lines of <base>/historico.jsonl (bench.py history_line); bench/trigger.py does the I/O.

The baseline is the most recent EARLIER round that may serve as one (base_ok):
  - a full set (`rapido` or `completo`; a confirmation rerun is `tarefas X,Y` and marked "base": false anyway);
  - one arm, on the default model (an --arm experiment or a --model sonnet run measures something else);
  - of an automatic trigger (canario-<version>, hash, semanal) or the calibration: a decision round run by hand (the
    PLN1176 `--arm` rounds on the REV tasks, gatilho pln1176-revisor and pln1176-revisor-haiku) or a manual one
    measures a question, not the agent as it runs;
  - not marked "base": false (bench.py --fora-da-base) and not listed in NOT_BASE or in the state's `fora_da_base`;
  - on the same worker model as the round being compared (`modelo_worker`, set by trigger.py from the model the worker
    really runs on): a round on another model is no baseline; a round that never recorded it (older ones) is taken;
  - not a round whose own comparison found a drop, confirmed or not (its status in the trigger's state): a bad round
    never becomes the yardstick;
  - not of a version that rollout.json refused.
With rounds written in order (one bench at a time, the lock of bench.py), the most recent earlier good round is the one
of the last released version, or of the same version before the instructions or the worker's model changed.

Per task, never round totals (rapido is 4 of the 10 tasks), and only for a task whose files did not change between the
two rounds (tarefas_hash_por_tarefa when both lines have it, else the global tarefas_hash): a changed task means "the
test changed", never "the agent got worse". A task with a harness error is out on that side.
  - aprovacao: fewer tasks approved than in the base, over the comparable tasks (the sum of each task's share of runs
    approved); the tasks whose share fell are the drops. Approved here is the MECHANICAL check green and no timeout:
    the judge never counts for the alert (bench.py keeps `mecanica` for this);
  - tokens / duracao: the task's mean per run more than 30% above the median of that task over the last WINDOW bases.
"""
import json, os, re, statistics

# rounds that must never be a baseline, by their `quando`. 29/11/2026 18:57: the calibration still ran with the
# launching session's team instance reaching the measured worker (the global SessionStart hook injected the agent's
# role), fixed in PLN1178 before the 19:22 round, which is the valid calibration.
NOT_BASE = {'2026-11-29T18:57:12-03:00': 'calibracao com o papel do agent injetado pelo hook da sessao'}
SLOWER = 1.30          # tokens or duration this much above the median is a drop
WINDOW = 5             # bases in the median
FULL_SETS = ('rapido', 'completo')
DROP_STATES = ('queda', 'queda_repetida', 'queda_nao_confirmada')
BASE_TRIGGERS = re.compile(r'^(?:canario-\d+(?:\.\d+)*|canario|hash|semanal|calibracao)$')
KINDS = {'aprovacao': 'aprovacao', 'tokens': 'tokens', 'duracao_s': 'duracao'}


def read_history(path):
    out = []
    try:
        f = open(path, encoding='utf-8')
    except OSError:
        return out
    with f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get('quando') and isinstance(d.get('bracos'), list):
                out.append(d)
    return out


def rid(rnd):
    """The id of a round: its file name (reserved with O_EXCL by bench.py), else its `quando`."""
    a = rnd.get('arquivo')
    return os.path.basename(a) if a else rnd.get('quando')


def one_arm(rnd):
    bs = rnd.get('bracos') or []
    return bs[0] if len(bs) == 1 else None


def version(rnd):
    b = one_arm(rnd)
    return b.get('plugin_versao') if b else None


def per_task(rnd):
    """{task id: {'n', 'ok', 'taxa', 'tokens', 'duracao_s'}}: runs, runs approved (mechanical, no timeout), their share
    and the means per run. Harness errors are out."""
    b = one_arm(rnd)
    out = {}
    for t in (b or {}).get('tarefas') or []:
        if t.get('estado') == 'erro_harness' or not t.get('id'):
            continue
        o = out.setdefault(t['id'], {'n': 0, 'ok': 0, 'tokens': 0.0, 'duracao_s': 0.0})
        o['n'] += 1
        o['ok'] += bool(t.get('mecanica')) and not t.get('timeout')
        o['tokens'] += t.get('tokens') or 0
        o['duracao_s'] += t.get('duracao_s') or 0
    for o in out.values():
        o['taxa'] = o['ok'] / o['n']
        o['tokens'] /= o['n']
        o['duracao_s'] /= o['n']
    return out


def base_ok(rnd, statuses=None, excluded=(), refused=()):
    """(True, None) or (False, why)."""
    if rnd.get('quando') in NOT_BASE: return False, NOT_BASE[rnd['quando']]
    if rnd.get('quando') in excluded or rid(rnd) in excluded: return False, 'marcada fora da base'
    if rnd.get('base') is False: return False, 'rodada fora da base'
    if rnd.get('conjunto') not in FULL_SETS: return False, f'conjunto parcial ({rnd.get("conjunto")})'
    if not BASE_TRIGGERS.match(str(rnd.get('gatilho') or '')):
        return False, f'gatilho {rnd.get("gatilho")} (nem automatico nem calibracao)'
    b = one_arm(rnd)
    if not b: return False, 'mais de um braco'
    if (b.get('modelo') or 'default') != 'default': return False, f'modelo {b.get("modelo")}'
    if b.get('plugin_versao') in refused: return False, f'versao {b.get("plugin_versao")} recusada no canario'
    st = (statuses or {}).get(rid(rnd))
    if st in DROP_STATES: return False, f'a propria rodada teve queda ({st})'
    return True, None


def worker_model(rnd):
    """The worker model recorded in the round, None when it did not record one."""
    return rnd.get('modelo_worker') or None


def bases(history, current, statuses=None, excluded=(), refused=()):
    """The rounds that may be a baseline, before `current` (by position: the file is in run order), most recent first,
    at most WINDOW."""
    key, mine = rid(current), worker_model(current)
    idx = next((i for i, r in enumerate(history) if rid(r) == key), len(history))
    out = []
    for r in reversed(history[:idx]):
        if mine and worker_model(r) and worker_model(r) != mine: continue
        if base_ok(r, statuses, excluded, refused)[0]:
            out.append(r)
            if len(out) == WINDOW: break
    return out


def comparable(cur, base, tid):
    ch, bh = cur.get('tarefas_hash_por_tarefa') or {}, base.get('tarefas_hash_por_tarefa') or {}
    if tid in ch and tid in bh: return ch[tid] == bh[tid]
    return bool(cur.get('tarefas_hash')) and cur.get('tarefas_hash') == base.get('tarefas_hash')


def compare_stats(now, cur, base_rounds):
    """Drops of the per-task stats `now` (of round `cur`, whose hashes say what is comparable) against the bases.
    None when there is no base or no task to compare; else {'base', 'base_versao', 'comparadas', 'quedas': [...]}."""
    if not base_rounds: return None
    last = base_rounds[0]
    stats = [(b, per_task(b)) for b in base_rounds]
    lt = stats[0][1]
    common = sorted(t for t in now if t in lt and comparable(cur, last, t))
    drops = []
    if sum(now[t]['taxa'] for t in common) < sum(lt[t]['taxa'] for t in common) - 1e-9:
        for t in common:
            if now[t]['taxa'] < lt[t]['taxa'] - 1e-9:
                drops.append({'id': t, 'tipo': 'aprovacao', 'agora': f'{now[t]["ok"]}/{now[t]["n"]}',
                              'base': f'{lt[t]["ok"]}/{lt[t]["n"]}'})
    seen = set(common)
    for t in sorted(now):
        for k in ('tokens', 'duracao_s'):
            hist = [s[t][k] for b, s in stats if t in s and comparable(cur, b, t)]
            if not hist: continue
            seen.add(t)
            med = statistics.median(hist)
            if med > 0 and now[t][k] > med * SLOWER:
                drops.append({'id': t, 'tipo': KINDS[k], 'agora': round(now[t][k], 1), 'mediana': round(med, 1),
                              'mais_pct': round((now[t][k] / med - 1) * 100)})
    if not seen: return None
    return {'base': rid(last), 'base_versao': version(last), 'comparadas': len(seen), 'quedas': drops}


def compare(current, history, statuses=None, excluded=(), refused=()):
    return compare_stats(per_task(current), current, bases(history, current, statuses, excluded, refused))


def merged(first, rerun):
    """The per-task stats of `first` with the rerun's in place of the tasks the rerun ran (the confirmation)."""
    out = per_task(first)
    out.update(per_task(rerun))
    return out


def key(drop):
    return f'{drop["id"]}:{drop["tipo"]}'


def describe(drop):
    if drop['tipo'] == 'aprovacao':
        return f'{drop["id"]} aprovada em {drop["agora"]} (base {drop["base"]})'
    unit = ' tokens' if drop['tipo'] == 'tokens' else ' s'
    return (f'{drop["id"]} {drop["tipo"]} {drop["mais_pct"]}% acima da mediana '
            f'({drop["agora"]:g}{unit}, mediana {drop["mediana"]:g}{unit})')

#!/usr/bin/env python3
"""Triggers and alert of the agents' benchmark (PLN1179): when bench.py runs on its own, and when Planou hears of it.

  trigger.py canario --version V [--plugin-dir D] [--instance A]   # rollout.py: the canary just released V
  trigger.py hash --instance A [--plugin-dir D] [--motivo TEXT]    # rollout.py: worker.md or the worker's model changed
  trigger.py semanal [--instance A]                                # agent-bench.timer, once a week
  trigger.py status                                                # the last triggers and the open drops
  trigger.py fora-da-base <arquivo da rodada | quando>             # a round that must never be a baseline

What each one runs: canario and hash the quick set (`--set rapido`, 1 run); semanal the full one (`--set completo
--runs 2`). Everything goes in the background (rollout.py starts this detached, the timer is its own service) and
never holds up a release: the canary has already decided when this starts.

1. Off unless the bench was calibrated on this machine (<base>/historico.jsonl exists) and AGENT_BENCH is not "0".
2. At most ONE quick set per local day, canario and hash added up (the version of the agent plugin goes out several
   times a day). A quick trigger after that day's run is only logged ("pulado"). The weekly one is apart.
3. Waits for memory and load like a heavy job (heavy.py's rule: MemAvailable and memory PSI, plus the 1-minute load
   under the number of CPUs), up to --wait-max, BEFORE taking the bench lock (a manual bench meanwhile is not refused
   with 75 by a trigger that is only waiting); still busy: logged ("adiado"), nothing runs. heavy.py's lock is NOT
   taken: a bench lasts up to an hour, and holding it would stop every other agent's build and test suite meanwhile.
4. One bench at a time: <base>/bench.lock (the same lock bench.py takes; this process holds it for the round and the
   confirmation and hands the open file to bench.py, BENCH_LOCK_FD). A quick trigger that finds it busy is logged
   ("ocupado") and leaves; the weekly one waits up to --wait-max.
5. The round is compared (bench/compare.py) with the most recent earlier round that may be a baseline: fewer tasks
   approved (mechanical check), or tokens or duration 30% above the task's median. The tasks that fell run again ONCE
   (`--tasks`, 1 run, --fora-da-base); only a drop the rerun repeats is confirmed.
6. A confirmed drop raises `alert --code bench --severity medium` in Planou, as the instance (--instance, else the
   canary of the agent plugin in rollout.json), ONCE: the drop stays open in the state while later rounds repeat it
   (no rerun, no alert, status queda_repetida) and closes when a round no longer shows it.

Files in <base> ($BENCH_HOME, else ~/.config/team/bench): gatilhos.jsonl (one line per trigger: rodou, pulado,
ocupado, adiado, desligado, falhou, with the comparison and the alert), estado.json (the day of the last quick set,
each round's status, the open drops, fora_da_base) and gatilhos.out (output of the detached runs).

Tests: AGENT_BENCH_RUN replaces `python3 bench.py`, AGENT_BENCH_PLANOU replaces `python3 -m watch_core.planou`; under
WATCH_CORE_TEST=1 a trigger without AGENT_BENCH_RUN runs nothing and one without AGENT_BENCH_PLANOU never alerts.
"""
import argparse, contextlib, datetime, fcntl, json, os, shlex, subprocess, sys, time

BENCH = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(BENCH)
SCRIPTS = os.path.join(PLUGIN, 'skills', 'agent', 'scripts')
sys.path.insert(0, BENCH)
sys.path.insert(0, SCRIPTS)
import compare   # noqa: E402

QUICK = ('canario', 'hash')
EX_TEMPFAIL = 75
WAIT_MAX = 7200
POLL = 30
ASSUNTO = 'bench-queda'


def base_dir(value=None):
    return os.path.abspath(os.path.expanduser(value or os.environ.get('BENCH_HOME') or '~/.config/team/bench'))


def stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def today():
    return datetime.date.today().isoformat()


def testing():
    return os.environ.get('WATCH_CORE_TEST') == '1'


# -- state and log ----------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def state(base):
    """estado.json under its own lock (never the bench lock: a skip is logged while a bench runs)."""
    os.makedirs(base, exist_ok=True)
    p = os.path.join(base, 'estado.json')
    with open(p + '.lock', 'a') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(p, encoding='utf-8') as f: st = json.load(f)
            if not isinstance(st, dict): st = {}
        except (OSError, ValueError):
            st = {}
        before = json.dumps(st, sort_keys=True)
        yield st
        if json.dumps(st, sort_keys=True) != before:
            tmp = f'{p}.tmp.{os.getpid()}'
            with open(tmp, 'w', encoding='utf-8') as f: json.dump(st, f, ensure_ascii=False, indent=1); f.write('\n')
            os.replace(tmp, p)


def read_state(base):
    with state(base) as st: return json.loads(json.dumps(st))


def log_event(home, gatilho, acao, /, **extra):
    line = {'quando': stamp(), 'gatilho': gatilho, 'acao': acao, **{k: v for k, v in extra.items() if v is not None}}
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, 'gatilhos.jsonl'), 'a', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(line, ensure_ascii=False) + '\n')
    print(f'bench {gatilho}: {acao}' + (f' ({extra["motivo"]})' if extra.get('motivo') else ''), flush=True)
    return line


# -- the gates --------------------------------------------------------------------------------------------------------

def enabled(base):
    if os.environ.get('AGENT_BENCH') == '0': return False, 'AGENT_BENCH=0'
    if not os.path.isfile(os.path.join(base, 'historico.jsonl')):
        return False, f'bench nao calibrado nesta maquina (sem {os.path.join(base, "historico.jsonl")})'
    return True, None


def quick_done_today(base):
    st = read_state(base)
    q = st.get('ultimo_rapido') or {}
    return q if q.get('dia') == today() else None


def reserve_quick(base, gatilho):
    """True and today's quick set is this one; False when another trigger already took the day (checked and reserved
    in one step under the state lock, so two triggers never both run)."""
    with state(base) as st:
        q = st.get('ultimo_rapido') or {}
        if q.get('dia') == today(): return False
        st['ultimo_rapido'] = {'dia': today(), 'gatilho': gatilho, 'quando': stamp()}
        return True


def lock(base, wait_s):
    """The fd holding <base>/bench.lock, or None (busy past wait_s)."""
    os.makedirs(base, exist_ok=True)
    fd = os.open(os.path.join(base, 'bench.lock'), os.O_RDWR | os.O_CREAT, 0o644)
    deadline = time.monotonic() + max(0, wait_s)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(min(POLL, max(0.1, deadline - time.monotonic())))


def load_busy():
    """The 1-minute load above the number of CPUs (from <proc>/loadavg, heavy.py's proc root)."""
    import heavy
    try:
        with open(os.path.join(heavy.proc_root(), 'loadavg')) as f: one = float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    cpus = os.cpu_count() or 1
    return f'carga {one:.1f} com {cpus} CPUs' if one > cpus else None


def wait_room(wait_s, poll=POLL):
    """None when memory and load leave room before the deadline, else what is busy."""
    import heavy
    deadline = time.monotonic() + max(0, wait_s)
    log = lambda m: print(f'bench: {m}', file=sys.stderr, flush=True)
    while True:
        ok, st = heavy.wait_memory(deadline, poll, log)
        if not ok: return f'memoria: {heavy.describe(st)}'
        busy = load_busy()
        if not busy: return None
        if time.monotonic() >= deadline: return busy
        time.sleep(min(poll, max(0.1, deadline - time.monotonic())))


# -- running bench.py -------------------------------------------------------------------------------------------------

def bench_cmd():
    env = os.environ.get('AGENT_BENCH_RUN')
    if env: return shlex.split(env)
    if testing(): return None
    return [sys.executable, os.path.join(BENCH, 'bench.py')]


def worker_model():
    """The model the measured worker runs on: the very function the hash trigger fingerprints (bench_kick)."""
    try:
        from watch_core import bench_kick
        return bench_kick.worker_model(), bench_kick.agent_file_model() == 'inherit'
    except Exception:
        return 'default', False


def run_bench(base, lock_fd, args):
    """(history line, None) of the round bench.py wrote, or (None, why).

    Every trigger resolves the worker's model here, the same way: the canary and hash triggers start from a session
    whose ANTHROPIC_MODEL reaches `claude -p`, the systemd timer's weekly one does not, so it is handed to bench.py
    explicitly (when worker.md has `model: inherit`; an explicit model of worker.md wins by itself) and recorded in
    the round (BENCH_WORKER_MODEL), so that compare.py never mixes models in a baseline."""
    cmd = bench_cmd()
    if not cmd: return None, 'WATCH_CORE_TEST=1 sem AGENT_BENCH_RUN: o bench real nunca roda num teste'
    model, inherits = worker_model()
    env = {**os.environ, 'BENCH_LOCK_FD': str(lock_fd), 'BENCH_HOME': base, 'BENCH_WORKER_MODEL': model}
    if inherits and model != 'default': env['ANTHROPIC_MODEL'] = model
    r = subprocess.run(cmd + ['run', *args, '--base-dir', base], env=env, pass_fds=(lock_fd,), text=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    sys.stderr.write(r.stderr[-4000:])
    lines = [x.strip() for x in r.stdout.splitlines() if x.strip()]
    if r.returncode != 0 or not lines:
        tail = (r.stderr.strip().splitlines() or ['sem saida'])[-1][:200]
        return None, f'bench.py saiu com {r.returncode}: {tail}'
    name = os.path.basename(lines[-1])
    for rnd in reversed(compare.read_history(os.path.join(base, 'historico.jsonl'))):
        if compare.rid(rnd) == name: return rnd, None
    return None, f'rodada {name} nao achada no historico'


def plugin_args(plugin_dir):
    return ['--plugin', plugin_dir] if plugin_dir else []


def released_plugin_dir():
    """The weekly set measures the last released version: its snapshot in ~/.cache/team/plugins, when there is one."""
    try:
        from watch_core import rollout
        v = rollout.last_released(rollout.load(), 'agent')
        d = os.path.join(rollout.cache_dir(), f'agent@{v}') if v else None
        return d if d and os.path.isfile(os.path.join(d, 'skills', 'agent', 'scripts', 'agent.py')) else None
    except Exception:
        return None


def rollout_info():
    """(canary instance of the agent plugin, versions rollout.json refused)."""
    try:
        from watch_core import rollout
        d = rollout.load() or {}
        refused = {v for v, r in rollout.versions(d, 'agent').items() if (r or {}).get('state') == 'refused'}
        return (d.get('canary') or {}).get('agent'), refused
    except Exception:
        return None, set()


# -- the alert --------------------------------------------------------------------------------------------------------

def alert(instance, title, context):
    """(True, None) or (False, why). The title says only fictitious data (task ids, numbers)."""
    env = os.environ.get('AGENT_BENCH_PLANOU')
    if env:
        cmd = shlex.split(env)
    elif testing():
        return False, 'WATCH_CORE_TEST=1 sem AGENT_BENCH_PLANOU: nenhum alerta real num teste'
    else:
        cmd = [sys.executable, '-m', 'watch_core.planou']
    if not instance: return False, 'sem instancia para o alerta (--instance, ou o canario do agent no rollout.json)'
    args = cmd + ['--agent', instance, 'alert', '--title', title[:250], '--code', 'bench', '--severity', 'medium',
                  '--context', context[:4000], '--assunto', ASSUNTO]
    try:
        r = subprocess.run(args, env={**os.environ, 'PYTHONPATH': SCRIPTS}, capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f'{type(e).__name__}: {e}'
    if r.returncode != 0:
        return False, (r.stderr.strip().splitlines() or [f'saiu com {r.returncode}'])[-1][:200]
    return True, None


# -- one trigger ------------------------------------------------------------------------------------------------------

def evaluate(base, gatilho, rnd, lock_fd, instance, plugin_dir):
    """Compare, confirm and alert. Returns the fields of the log line."""
    hist = compare.read_history(os.path.join(base, 'historico.jsonl'))
    canary, refused = rollout_info()
    instance = instance or canary
    with state(base) as st:
        statuses, excluded = dict(st.get('rodadas') or {}), list(st.get('fora_da_base') or [])
        active = dict(st.get('quedas_ativas') or {})
    res = compare.compare(rnd, hist, statuses, excluded, refused)
    me = compare.rid(rnd)
    out = {'rodada': me, 'versao': compare.version(rnd)}
    status, confirmed, new_active = 'ok', [], {}
    if res is None:
        status = 'sem_base'
        out['motivo'] = 'nenhuma rodada anterior serve de base (ou as tarefas mudaram)'
    else:
        out['base'] = res['base']
        drops = {compare.key(d): d for d in res['quedas']}
        out['quedas'] = [compare.describe(d) for d in res['quedas']]
        new_active = {k: v for k, v in active.items() if k in drops}         # a drop no longer shown is closed
        fresh = {k: d for k, d in drops.items() if k not in active}
        if not drops:
            status = 'ok'
        elif not fresh:
            status = 'queda_repetida'
            out['motivo'] = 'mesma queda ja alertada: sem nova rodada de confirmacao nem alerta'
        else:
            ids = sorted({d['id'] for d in fresh.values()})
            again, why = run_bench(base, lock_fd, ['--tasks', ','.join(ids), '--runs', '1', '--trigger',
                                                   f'{gatilho}-confirma', '--fora-da-base', *plugin_args(plugin_dir)])
            if again is None:
                status = 'queda_nao_confirmada'
                out['motivo'] = f'a confirmacao nao rodou: {why}'
            else:
                out['confirmacao'] = compare.rid(again)
                res2 = compare.compare_stats(compare.merged(rnd, again), rnd,
                                             compare.bases(hist, rnd, statuses, excluded, refused))
                confirmed = [d for d in (res2 or {}).get('quedas', []) if compare.key(d) in fresh]
                status = 'queda' if confirmed else 'queda_nao_confirmada'
                out['confirmadas'] = [compare.describe(d) for d in confirmed]
    if confirmed:
        title = (f'Benchmark dos agentes: queda confirmada em {", ".join(sorted({d["id"] for d in confirmed}))} '
                 f'(agent {compare.version(rnd) or "?"}, gatilho {gatilho})')
        ctx = '\n'.join([f'Rodada {me} contra a base {res["base"]} (agent {res["base_versao"] or "?"}), '
                         f'confirmada na rodada {out["confirmacao"]}:'] +
                        [f'- {compare.describe(d)}' for d in confirmed] +
                        [f'Arquivos em {os.path.join(base, "rodadas")}; nova queda igual nao alerta de novo.'])
        ok, why = alert(instance, title, ctx)
        out['alerta'] = 'enviado' if ok else f'nao enviado: {why}'
        if ok:
            for d in confirmed: new_active[compare.key(d)] = {'desde': me, 'versao': compare.version(rnd)}
    with state(base) as st:
        st.setdefault('rodadas', {})[me] = status
        st['quedas_ativas'] = new_active
    out['status'] = status
    return out


def cmd_trigger(kind, a):
    base = base_dir(a.base_dir)
    gatilho = f'canario-{a.version}' if kind == 'canario' and a.version else kind
    on, why = enabled(base)
    if not on:
        print(f'bench {gatilho}: desligado ({why})', flush=True)
        return 0
    quick = kind in QUICK
    if quick:
        q = quick_done_today(base)
        if q:
            log_event(base, gatilho, 'pulado', motivo=f'ja rodou um conjunto rapido hoje ({q.get("gatilho")})',
                      detalhe=a.motivo)
            return 0
    busy = wait_room(a.wait_max)
    if busy:
        log_event(base, gatilho, 'adiado', motivo=f'sem folga ate {a.wait_max} s: {busy}', detalhe=a.motivo)
        return EX_TEMPFAIL
    fd = lock(base, 0 if quick else a.wait_max)
    if fd is None:
        log_event(base, gatilho, 'ocupado', motivo='outro bench rodando (bench.lock)', detalhe=a.motivo)
        return 0
    try:
        if quick and not reserve_quick(base, gatilho):
            q = quick_done_today(base) or {}
            log_event(base, gatilho, 'pulado', motivo=f'ja rodou um conjunto rapido hoje ({q.get("gatilho")})',
                      detalhe=a.motivo)
            return 0
        plugin_dir = a.plugin_dir if quick else (a.plugin_dir or released_plugin_dir())
        args = (['--set', 'rapido', '--runs', '1'] if quick else ['--set', 'completo', '--runs', '2'])
        rnd, why = run_bench(base, fd, args + ['--trigger', gatilho, *plugin_args(plugin_dir)])
        if rnd is None:
            log_event(base, gatilho, 'falhou', motivo=why, detalhe=a.motivo)
            return 1
        out = evaluate(base, gatilho, rnd, fd, a.instance, plugin_dir)
        log_event(base, gatilho, 'rodou', detalhe=a.motivo, modelo=compare.worker_model(rnd), **out)
        return 0
    finally:
        os.close(fd)


def cmd_status(a):
    base = base_dir(a.base_dir)
    st = read_state(base)
    q = st.get('ultimo_rapido') or {}
    print(f'ultimo conjunto rapido: {q.get("dia") or "-"} ({q.get("gatilho") or "-"})')
    act = st.get('quedas_ativas') or {}
    print('quedas abertas: ' + (', '.join(f'{k} desde {v.get("desde")}' for k, v in sorted(act.items())) or 'nenhuma'))
    try:
        with open(os.path.join(base, 'gatilhos.jsonl'), encoding='utf-8') as f: lines = f.readlines()[-10:]
    except OSError:
        lines = []
    for ln in lines:
        try: d = json.loads(ln)
        except ValueError: continue
        print(f'{d.get("quando")}  {d.get("gatilho")}: {d.get("acao")}'
              + (f' {d.get("status")}' if d.get('status') else '') + (f' ({d["motivo"]})' if d.get('motivo') else ''))
    return 0


def cmd_not_base(a):
    base = base_dir(a.base_dir)
    with state(base) as st:
        lst = st.setdefault('fora_da_base', [])
        if a.rodada not in lst: lst.append(a.rodada)
    print(f'{a.rodada}: nunca serve de base')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='trigger.py', description='Gatilhos e alerta do benchmark dos agentes (PLN1179)')
    ap.add_argument('--base-dir', help='pasta das rodadas (padrao $BENCH_HOME ou ~/.config/team/bench)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('canario', 'hash', 'semanal'):
        p = sub.add_parser(name)
        p.add_argument('--version')
        p.add_argument('--plugin-dir', help='a copia do plugin em teste (o snapshot do canario)')
        p.add_argument('--instance', help='quem alerta no Planou (padrao: o canario do agent no rollout.json)')
        p.add_argument('--motivo', help='o que mudou (vai na linha do gatilhos.jsonl)')
        p.add_argument('--wait-max', type=int, default=WAIT_MAX, help='segundos de espera por memoria, carga e trava')
    sub.add_parser('status')
    p = sub.add_parser('fora-da-base')
    p.add_argument('rodada', help='o arquivo da rodada (AAAA-MM-DD-HHMM-<gatilho>.md) ou o quando dela')
    a = ap.parse_args(argv)
    if a.cmd == 'status': return cmd_status(a)
    if a.cmd == 'fora-da-base': return cmd_not_base(a)
    if a.cmd == 'canario' and not a.version: ap.error('canario precisa de --version')
    return cmd_trigger(a.cmd, a)


if __name__ == '__main__':
    sys.exit(main())

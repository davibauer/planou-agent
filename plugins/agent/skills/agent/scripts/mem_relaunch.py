#!/usr/bin/env python3
"""mem_relaunch.py: a runner that Claude Code stopped for lack of memory comes back on its own once the memory is back
(PLN1187).

How the runner dies: Claude Code itself (not the kernel OOM killer) stops the background tasks of an idle session when
the machine is critically low on memory. The session gets a task notification with <status>killed</status>, the
summary "Background command ... was stopped because the system is running low on memory" and a note "Do not start it
again on your own ... start it again only when asked". The model obeyed the note and the agent stayed down until the
person asked. The user wants the opposite: wait for the memory and relaunch. Only the session can relaunch (a process
started outside its Bash tool is no task of the session, and its end wakes nobody), and a background task lives at most
its Bash timeout (the runner's cycle, PLN0144), so a single waiter of 2 h cannot exist. The wait lives in runner.sh:

  python3 mem_relaunch.py gate <root> <instance> [transcript]   runner.sh at start (after runner.pid): GO, WAIT or GIVEUP
  python3 mem_relaunch.py wait <root> <instance>   while the gate says WAIT (in the background, under espera):
                                                   exit 0 = the memory is back, 4 = gave up (the 2 h ran out); any
                                                   other end (a traceback, a kernel OOM kill) is an early death that
                                                   runner.sh starts again within the cycle, never a cycle end

The session relaunches the runner as always (the Stop hook says so even with the harness note, stop_guard.py); the new
runner sees the death and waits, alive (the Stop hook stays quiet, `runner.sh stop` stops it), until MemAvailable >=
AGENT_MEM_RELAUNCH_MIN_AVAIL_MB (6144) and PSI "full avg60" <= AGENT_MEM_RELAUNCH_MAX_FULL (5) in
AGENT_MEM_RELAUNCH_READS (3) reads in a row, AGENT_MEM_RELAUNCH_STEP_S (30) apart; then the normal start goes on. A
wait that reaches the end of the cycle leaves as `== RUNNER CICLO` and the next runner goes on waiting, with the same
start (cache/runner/mem_espera). A runner stopped again while it waits (the reaper takes any idle background task) is
the same episode: no new drop, the same 2 h. Gives up (== MEMORIA NAO LIBEROU, a medium alert in Planou, the largest
process named) after AGENT_MEM_RELAUNCH_MAX_S (7200) of waiting, or at the drop after the AGENT_MEM_RELAUNCH_MAX_DAY (3)
relaunches of the local day (the 4th drop). After a give-up the Stop hook stays quiet and the next start (someone started it on purpose) clears it and
starts normally, the count of the day from zero.

Which death counts (dedup by the tool_use id of the launch the notice names, kept in mem_relaunch.json):
  - cache/runner/mem_morte: written by the Stop hook (stop_guard.py) when the notice names the last background launch
    of the runner in the session's transcript;
  - the session transcript (cache/planou/transcript.path, written by the conversation pump when Planou is on; else the
    one runner.sh finds by the session it belongs to, sessions/<pid>.json, and passes as [transcript]; runner.sh drops a
    transcript.path that names another session, a stale one of a pump that stopped): the last task
    notification about any background launch of `runner.sh <instance>` is the low memory one. This covers a session
    that relaunched before its turn ended (no Stop hook yet: it sees the runner alive and writes no mem_morte). Only
    the last AGENT_MEM_RELAUNCH_TAIL_MB (8) of the transcript are read, the launch and its notice with them; runner.sh
    runs the gate only when that tail has the notice's own end (MARK, which no instruction text carries).
A runner that ended any other way (a wake, a cycle, a stop, a crash, a kernel OOM kill) starts as before. Memory and
pressure come from AGENT_MEM_PROC (default /proc), as heavy.py.
"""
import json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
import heavy  # noqa: E402

STATE = 'mem_relaunch.json'    # cache/runner: {"day": "YYYY-MM-DD", "drops": n, "handled": "<tool_use id>"}
WAITING = 'mem_espera'         # cache/runner: "<since epoch> <tool_use id>" while an episode waits (stop removes it)
GAVE_UP = 'mem_desistiu'       # cache/runner: "<epoch> <why>" after a give-up; the next start clears it
PENDING = 'mem_morte'          # cache/runner: the tool_use id of the launch the harness stopped (from the Stop hook)
EX_GIVEUP = 4
NOTICE = b'<task-notification>'
TID_RE = re.compile(rb'<tool-use-id>([^<\s]+)</tool-use-id>')
LOW_MEMORY = b'stopped because the system is running low on memory'
MARK = b'running low on memory</summary>'   # the notice as the harness writes it (runner.sh greps the same, raw)


def knobs():
    n = heavy._env_num
    return {'min_mb': n('AGENT_MEM_RELAUNCH_MIN_AVAIL_MB', 6144, int), 'max_full': n('AGENT_MEM_RELAUNCH_MAX_FULL', 5.0),
            'reads': max(1, n('AGENT_MEM_RELAUNCH_READS', 3, int)), 'step': max(0.0, n('AGENT_MEM_RELAUNCH_STEP_S', 30.0)),
            'max_s': n('AGENT_MEM_RELAUNCH_MAX_S', 7200, int), 'max_day': max(1, n('AGENT_MEM_RELAUNCH_MAX_DAY', 3, int)),
            'tail': max(1, n('AGENT_MEM_RELAUNCH_TAIL_MB', 8, int)) << 20}


def criteria(k=None):
    k = k or knobs()
    gb = k['min_mb'] / 1024
    return (f'disponivel >= {gb:g} GB e full avg60 <= {k["max_full"]:g} em {k["reads"]} leituras seguidas; '
            f'desiste depois de {k["max_s"] // 60} min ou na {k["max_day"] + 1}a queda do dia')


def good(st, k=None):
    """The memory is back: enough available and little full pressure; a value the kernel does not give is no veto."""
    k = k or knobs()
    a, f = st.get('avail_mb'), st.get('full60')
    return (a is None or a >= k['min_mb']) and (f is None or f <= k['max_full'])


def describe(st):
    parts = []
    if st.get('avail_mb') is not None: parts.append(f'disponivel {st["avail_mb"]} MB')
    if st.get('full60') is not None: parts.append(f'full avg60 {st["full60"]:.1f}')
    if st.get('swap_total_mb'): parts.append(f'swap {st["swap_used_mb"]}/{st["swap_total_mb"]} MB')
    return ', '.join(parts) or 'memoria ilegivel'


def largest():
    """The process with the most resident memory, by name only (its arguments may carry a secret)."""
    try:
        out = subprocess.run(['ps', '-eo', 'rss=,comm=', '--sort=-rss'], capture_output=True, text=True,
                             timeout=5).stdout.splitlines()
        rss, comm = out[0].split(None, 1)
        return f'maior processo: {comm.strip()} ({int(rss) // 1024} MB)'
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return 'maior processo: ilegivel'


def _read(path):
    try:
        with open(path) as f: return f.read().strip()
    except OSError: return None


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w') as f: f.write(text)
    os.replace(tmp, path)


def _rm(path):
    try: os.remove(path)
    except OSError: pass


def note_reap(rdir, tid):
    """The Stop hook saw the harness notice for this launch: left for the runner's start (which dedups it)."""
    try: _write(os.path.join(rdir, PENDING), f'{tid}\n')
    except OSError: pass


def tail_lines(path, nbytes):
    """The lines in the last nbytes of the file (a transcript may hold hundreds of MB: never read it all). A first line
    cut in the middle is harmless: it is no JSON for a launch, and a notice counts only from its own head."""
    with open(path, 'rb') as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - nbytes))
        return f.read().split(b'\n')


def last_runner_notice(transcript, inst, nbytes=None):
    """(tool_use id, low_memory) of the LAST task notification about a background launch of `runner.sh <inst>` in the
    last nbytes of the transcript (the launch must be there too), or None. A line may hold several notifications: each
    one is read on its own."""
    if not transcript or not os.path.isfile(transcript): return None
    import stop_guard
    ids = set()
    try:
        lines = tail_lines(transcript, nbytes or knobs()['tail'])
        stop_guard.launches_in(lines, inst, ids)
        if not ids: return None
        last = None
        for raw in lines:
            if NOTICE not in raw: continue
            for part in raw.split(NOTICE)[1:]:
                m = TID_RE.search(part)
                if m and m.group(1).decode(errors='replace') in ids:
                    last = (m.group(1).decode(errors='replace'), LOW_MEMORY in part)
        return last
    except (OSError, ValueError): return None


def new_death(root, rdir, inst, handled, transcript=None):
    """The tool_use id of a launch of the runner the harness stopped for memory and not handled yet, else None.
    transcript: the session's, as runner.sh found it (transcript.path when it names this session, else by the session
    file); transcript.path only for a call without it (a stale one, Planou off, may name an older session)."""
    tid = (_read(os.path.join(rdir, PENDING)) or '').split()
    if tid and tid[0] != handled: return tid[0]
    transcript = transcript or _read(os.path.join(root, 'cache', 'planou', 'transcript.path'))
    last = last_runner_notice(transcript, inst)
    if last and last[1] and last[0] != handled: return last[0]
    return None


def load(rdir):
    try:
        with open(os.path.join(rdir, STATE)) as f: st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError): return {}


def waiting_since(rdir):
    f = (_read(os.path.join(rdir, WAITING)) or '').split()
    try: return int(f[0])
    except (IndexError, ValueError): return None


def give_up(rdir, inst, since, why, now):
    """Marks the give-up (the Stop hook goes quiet) and ends the episode. Returns (ref, text) for runner.sh."""
    st = heavy.mem_state()
    text = f'{why} ({describe(st)}; {largest()})'
    _write(os.path.join(rdir, GAVE_UP), f'{int(now)} {text}\n')
    _rm(os.path.join(rdir, WAITING))
    return f'mem-{inst}-{int(since)}', text


def gate(root, inst, now=None, transcript=None):
    """What runner.sh does at start: ('GO', '-', note), ('WAIT', since, text) or ('GIVEUP', ref, text)."""
    k, now = knobs(), int(now if now is not None else time.time())
    rdir = os.path.join(root, 'cache', 'runner')
    st = load(rdir)
    today = time.strftime('%Y-%m-%d', time.localtime(now))
    if st.get('day') != today: st = {'day': today, 'drops': 0, 'handled': st.get('handled')}
    note = ''
    if os.path.exists(os.path.join(rdir, GAVE_UP)):
        # gave up before, and the Stop hook stays quiet then: this start was asked on purpose. Start normally.
        _rm(os.path.join(rdir, GAVE_UP)); _rm(os.path.join(rdir, WAITING))
        st['drops'] = 0
        note = 'relancado depois de desistir de esperar a memoria: segue normal'
    tid = new_death(root, rdir, inst, st.get('handled'), transcript)
    since = waiting_since(rdir)
    out = None
    if tid:
        st['handled'] = tid
        if since is None:                          # a new episode; a stop during the wait is the same one
            st['drops'] = int(st.get('drops') or 0) + 1
            since = now
            if st['drops'] > k['max_day']:            # max_day relaunches a day: the next drop gives up
                out = ('GIVEUP', *give_up(rdir, inst, since, f'{st["drops"]}a queda do runner por memoria hoje', now))
            else:
                _write(os.path.join(rdir, WAITING), f'{since} {tid}\n')
    _rm(os.path.join(rdir, PENDING))
    try: _write(os.path.join(rdir, STATE), json.dumps(st) + '\n')
    except OSError: pass
    if out: return out
    if since is None: return ('GO', '-', note)
    if now - since >= k['max_s']:
        return ('GIVEUP', *give_up(rdir, inst, since, f'a memoria nao liberou em {k["max_s"] // 60} min', now))
    mins = (now - since) // 60
    return ('WAIT', str(since), f'o Claude Code parou o runner por falta de memoria ha {mins} min '
            f'(queda {st.get("drops") or 1} do dia); esperando {criteria(k)}; agora {describe(heavy.mem_state())}')


def wait(root, inst, sleep=time.sleep, clock=time.time):
    """Polls the memory until it is back (0, the episode ends) or the episode reaches max_s (EX_GIVEUP). Prints one
    line: '<minutes> <text>' or '<ref> <text>'."""
    k = knobs()
    rdir = os.path.join(root, 'cache', 'runner')
    since = waiting_since(rdir)
    if since is None: print('0 sem espera'); return 0
    ok = 0
    while True:
        now = clock()
        if now - since >= k['max_s']:
            ref, text = give_up(rdir, inst, since, f'a memoria nao liberou em {k["max_s"] // 60} min', now)
            print(f'{ref} {text}'); return EX_GIVEUP
        st = heavy.mem_state()
        ok = ok + 1 if good(st, k) else 0
        if ok >= k['reads']:
            _rm(os.path.join(rdir, WAITING))
            print(f'{int((now - since) // 60)} {describe(st)}'); return 0
        sleep(k['step'])


def main(argv):
    if len(argv) not in (3, 4) or argv[0] not in ('gate', 'wait') or (len(argv) == 4 and argv[0] != 'gate'):
        print('uso: mem_relaunch.py gate <root> <instancia> [transcript] | wait <root> <instancia>', file=sys.stderr)
        return 2
    cmd, root, inst = argv[:3]
    if cmd == 'gate':
        print(' '.join(x for x in gate(root, inst, transcript=(argv[3:] or [None])[0] or None) if x))
        return 0
    return wait(root, inst)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

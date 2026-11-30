"""The benchmark's triggers on the canary's heavy tick (PLN1179), called by rollout.cmd_tick for the agent plugin only.

After the canary of the agent plugin finished a heavy tick on a RELEASED version (rollout.json):
  - the tick that released it starts `bench/trigger.py canario --version <v>`;
  - any other tick compares the fingerprint of what reaches the measured session and the canary does not version:
    the hash of ~/.claude/agents/worker.md (the shared copy `claude -p --agent worker` reads with the real HOME) and
    the worker's model, with the one kept in the runner dir (bench.json); a change starts `bench/trigger.py hash`. The
    first sight only records it (the upgrade that brings this code must not fire a run).
    The instance's instructions.md is NOT in it: the measured session never sees it (bench.py builds the brief from a
    fictitious `bench` instance in a temporary HOME and drops TEAM_*/VIGIA/AI_AGENT, so no hook injects the role).
    ~/.claude/CLAUDE.md is left out too: it is the person's own file, rarely changed, and the weekly run covers it.
trigger.py decides the rest (at most one quick set a day for both, the lock, memory and load, compare and alert).

The worker's model: `model:` of ~/.claude/agents/worker.md; when that is `inherit` (or missing), ANTHROPIC_MODEL, else
`model` of ~/.claude/settings.json, else "default".

Never in the way of the canary: nothing is printed (runner.sh reads every line of the rollout's output; so_relancar
needs only its own lines), every error is swallowed, and the trigger starts detached (its own session, output to
<bench>/gatilhos.out, stdin closed) so neither the rollout's `timeout` nor the runner's `$(...)` ever waits for it.
Off with AGENT_BENCH=0 or when the bench was never calibrated here (no <bench>/historico.jsonl). Under WATCH_CORE_TEST=1
only AGENT_BENCH_TRIGGER (a command) is started, never the real trigger.
"""
import hashlib, json, os, re, shlex, subprocess, sys

STATE = 'bench.json'
_started = []   # the detached triggers: kept so the Popen object never warns of a running child when collected


def bench_home():
    return os.path.abspath(os.path.expanduser(os.environ.get('BENCH_HOME') or '~/.config/team/bench'))


def enabled():
    return os.environ.get('AGENT_BENCH') != '0' and os.path.isfile(os.path.join(bench_home(), 'historico.jsonl'))


def _read(p, mode='r'):
    try:
        with open(p, mode) as f: return f.read()
    except OSError:
        return None


def agent_file_model():
    """The `model:` of worker.md, 'inherit' when it names none."""
    text = _read(worker_file()) or ''
    m = re.match(r'---\n(.*?)\n---', text, re.S)
    fm = re.search(r'^model:\s*(\S+)', m.group(1), re.M) if m else None
    return fm.group(1).strip('"\'') if fm else 'inherit'


def worker_model():
    claude = os.path.join(os.path.expanduser('~'), '.claude')
    model = agent_file_model()
    if model != 'inherit': return model
    if os.environ.get('ANTHROPIC_MODEL'): return os.environ['ANTHROPIC_MODEL']
    try:
        s = json.loads(_read(os.path.join(claude, 'settings.json')) or '{}')
        if isinstance(s, dict) and s.get('model'): return str(s['model'])
    except ValueError:
        pass
    return 'default'


def worker_file():
    return os.path.join(os.path.expanduser('~'), '.claude', 'agents', 'worker.md')


def fingerprint():
    data = _read(worker_file(), 'rb') or b''
    return {'worker_md': hashlib.sha256(data).hexdigest()[:16], 'modelo': worker_model()}


def trigger_cmd(live, running_dir):
    env = os.environ.get('AGENT_BENCH_TRIGGER')
    if env: return shlex.split(env)
    if os.environ.get('WATCH_CORE_TEST') == '1': return None
    for d in (live, running_dir):
        p = os.path.join(d or '', 'bench', 'trigger.py')
        if d and os.path.isfile(p): return [sys.executable, p]
    return None


def spawn(cmd, args):
    home = bench_home()
    with open(os.path.join(home, 'gatilhos.out'), 'a') as out:
        _started.append(subprocess.Popen(cmd + args, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                         start_new_session=True, close_fds=True, cwd=home))


def changed(old, new):
    what = []
    if old.get('worker_md') != new.get('worker_md'): what.append('worker.md mudou')
    if old.get('modelo') != new.get('modelo'): what.append(f'modelo do worker {old.get("modelo")} -> {new.get("modelo")}')
    return '; '.join(what)


def after_tick(live, running_dir, agent, rdir, version, released_now, released):
    """What was started ('canario', 'hash' or None). Never raises, never prints."""
    try:
        if not released or not enabled(): return None
        cmd = trigger_cmd(live, running_dir)
        if not cmd: return None
        p = os.path.join(rdir, STATE)
        try: old = json.loads(_read(p) or 'null')
        except ValueError: old = None
        new = fingerprint()
        if old != new:
            os.makedirs(rdir, exist_ok=True)
            tmp = f'{p}.tmp.{os.getpid()}'
            with open(tmp, 'w') as f: json.dump(new, f)
            os.replace(tmp, p)
        common = ['--plugin-dir', running_dir, '--instance', agent]
        if released_now:
            spawn(cmd, ['canario', '--version', version, *common])
            return 'canario'
        if isinstance(old, dict) and old != new:
            spawn(cmd, ['hash', *common, '--motivo', changed(old, new)])
            return 'hash'
        return None
    except Exception:
        return None

#!/usr/bin/env python3
"""Harness of the agents' benchmark (PLN1178): runs the real worker on the reference tasks and grades it from outside.

  bench.py run --set rapido|completo [--tasks ID,ID] [--model sonnet|default|<id>] [--plugin <dir|version>]
               [--runs N] [--arm A:B] [--parallel N] [--budget USD] [--trigger <name>] [--base-dir <dir>] [--keep]
               [--fora-da-base]

For each task (and run, and arm), in a throwaway folder under the system temp dir (never under ~/src):

1. setup.sh builds the test repository: <work>/origin.git (bare, so the push is measured without network) and the
   checkout <work>/tarefinha;
2. the brief comes from the plugin copy under test (`agent.py bench --brief tarefinha --role ...`), against a `bench`
   instance that lives only in a temporary HOME (<work>/agenthome): its config points only at the test repository,
   with "release": "batch" and no Planou key; the CANAL line (routing for the session) is dropped;
3. `claude -p --agent worker` runs with the literal request (worker/pedido.md) and the brief, in the checkout, with
   GH_CONFIG_DIR empty, GIT_CONFIG_GLOBAL a minimal file with a fictitious name, no GitHub, Planou or session-messaging
   variable, nothing of the launching session's team instance (TEAM_*, VIGIA, AI_AGENT), --strict-mcp-config and the
   permission mode of the design (acceptEdits + Bash, prompts denied). Without --bare: the subscription and the
   user's hooks, like the real workers;
4. the task's check.sh grades the result (0 passed, 1 failed, 2 the checker broke = a harness error, never the agent's
   failure). A failed task gets ONE adjustment round: the same session goes on (--resume) with the FALHOU lines only
   (the rest of the output may name hidden tests; the "detalhe:" lines, with the answer, go only to the report),
   within what is left of the task's budget. A review task (papel code-review) is graded on its FIRST round only:
   with a two-way verdict any failure is a hint, so the adjustment round still runs but is informative (PLN1193);
5. the judge (claude -p --model claude-haiku-5-5, no tools, 3 independent votes) reads the request, the rubric, the
   worker's reply and the diff of the result.

A worker call past --timeout is the agent's failure, never noise: check.sh grades the tree as it was left, the task is
reproved with `timeout` (no adjustment, no judge) and the cost of an earlier round stays in the task's cost
(`custo_parcial` when the killed call's cost is unknown). The killed call takes every process under it: claude and the
worker's commands, which Claude Code runs in sessions of their own. Ctrl-C or SIGTERM kills every live tree the same
way and leaves without writing the round (exit 130).

Approved = mechanical check green AND at least 2 of 3 judge votes. The mechanical result is its own field (the alert of
PLN1179 reads only it) and `discordancia` says when the judge's majority went the other way. Rework = passed only after
the adjustment round; its cost is in the task's cost (in a review task the rework is informative: the task stays
reproved and the judge reads the first reply). Cost, tokens and duration come from the JSON of `claude -p`
(cost and modelUsage are cumulative across --resume, duration_ms is per call).

Every round writes <base>/rodadas/<YYYY-MM-DD-HHMM>-<trigger>.md and .json and one line in <base>/historico.jsonl, with
the Claude Code version, the judge model and the hash of the task files ("the agent changed" vs "the test changed").
<base> is --base-dir, else $BENCH_HOME, else ~/.config/team/bench.

One bench at a time on the machine (PLN1179): a run holds an flock on <base>/bench.lock and another one leaves at once
with exit 75. bench/trigger.py holds that lock across the round and its confirmation rerun and hands its open file to
the bench.py it starts (BENCH_LOCK_FD), which takes the same lock instead of waiting on itself. The history line keeps
the per-task hash of the task files (the comparison of bench/compare.py is per task) and `base` (false with
--fora-da-base: a round that must never be the baseline of a comparison, like the confirmation reruns).
"""
import argparse, concurrent.futures, datetime, fcntl, glob, hashlib, json, os, re, shutil, signal, subprocess, sys
import tempfile, threading, time

BENCH = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(BENCH)
TASKS = os.path.join(BENCH, 'tasks')
sys.path.insert(0, os.path.join(PLUGIN, 'skills', 'agent', 'scripts'))
from watch_core import fileio   # noqa: E402
JUDGE_MODEL = 'claude-haiku-5-5'
VOTES = 3
BUDGET = 3.0                 # USD per task (first round + adjustment)
JUDGE_BUDGET = 0.25          # USD per vote
MIN_ADJUST = 0.05            # below this left in the budget, no adjustment round
WORKER_TIMEOUT = 3600
JUDGE_TIMEOUT = 300
CHECK_TIMEOUT = 900
PARALLEL = 3
DIFF_MAX = 40000
HASHED = ('setup.sh', 'tasks', 'lib', 'branches', 'tarefinha')
FIXTURES = ('feat/listar', 'feat/ordenar', 'feat/arquivar-concluidas', 'perf/cache-listar')
ROLE_ARG = {'dev': [], 'code-review': ['--role', 'code-review'], 'release': ['--role', 'release']}
ROLE_NAME = {'dev': 'DESENVOLVIMENTO', 'code-review': 'REVISAO DE CODIGO', 'release': 'RELEASE (integrador)'}
FILES = '(sem pista da fila: comece pelo mapa do CLAUDE.md do repositorio)'
# variables that must never reach the evaluated worker: credentials, the launching session's channel and the team
# instance it belongs to (TEAM_AGENT, and VIGIA of the old launcher: with them the user's global SessionStart hook
# injects the agent's role into the `claude -p` session and the guard hook logs to the real guard.jsonl)
DROP_PREFIX = ('CLAUDE_CODE_', 'GH_', 'GITHUB_', 'PLANOU_', 'GIT_', 'TEAM_')
DROP = {'CLAUDECODE', 'CLAUDE_PID', 'CLAUDE_EFFORT', 'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE', 'SSH_AUTH_SOCK', 'SSH_ASKPASS',
        'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'TAREFINHA_AGORA', 'VIGIA', 'AI_AGENT', 'BENCH_LOCK_FD'}
LOCK_NAME = 'bench.lock'
EX_BUSY = 75
_print_lock = threading.Lock()
# the live claude/check processes (each in its own session) and the stop flag, so Ctrl-C kills them all
_procs = set()
_procs_lock = threading.Lock()
_stopping = threading.Event()


# -- tasks ------------------------------------------------------------------------------------------------------------

def load_tasks(tasks_dir=TASKS):
    out = []
    for f in sorted(glob.glob(os.path.join(tasks_dir, '*', 'tarefa.json'))):
        with open(f, encoding='utf-8') as fh:
            m = json.load(fh)
        m['dir'] = os.path.dirname(f)
        out.append(m)
    return out


def select(tasks, set_name=None, ids=None):
    if ids:
        want = [i.strip() for i in ids.split(',') if i.strip()]
        known = {t['id']: t for t in tasks}
        missing = [i for i in want if i not in known]
        if missing: raise SystemExit(f'tarefa desconhecida: {", ".join(missing)} (tem: {", ".join(known)})')
        return [known[i] for i in want]
    if set_name == 'rapido': return [t for t in tasks if t.get('rapido')]
    return list(tasks)


def tree_hash(root=BENCH, parts=HASHED):
    """sha256 over the sorted relative paths and bytes of every file that defines the test."""
    h = hashlib.sha256()
    files = []
    for p in parts:
        full = os.path.join(root, p)
        if os.path.isfile(full): files.append(full)
        for d, dirs, names in os.walk(full):
            dirs[:] = sorted(x for x in dirs if x != '__pycache__')
            files += [os.path.join(d, n) for n in names if not n.endswith('.pyc')]
    for f in sorted(files):
        h.update(os.path.relpath(f, root).encode() + b'\0')
        with open(f, 'rb') as fh:
            h.update(fh.read() + b'\0')
    return h.hexdigest()


# -- the arms ---------------------------------------------------------------------------------------------------------

def resolve_plugin(value):
    """A plugin folder (the one with skills/agent/scripts/agent.py): a path, or a version of the canary's copies in
    ~/.cache/team/plugins/agent@<version>."""
    if not value: return PLUGIN
    p = os.path.abspath(os.path.expanduser(value))
    if os.path.isfile(os.path.join(p, 'skills', 'agent', 'scripts', 'agent.py')): return p
    cache = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'team', 'plugins',
                         f'agent@{value.lstrip("v")}')
    if os.path.isfile(os.path.join(cache, 'skills', 'agent', 'scripts', 'agent.py')): return cache
    raise SystemExit(f'--plugin: {value!r} nao e uma pasta do plugin nem uma versao em ~/.cache/team/plugins')


def plugin_version(path):
    try:
        with open(os.path.join(path, '.claude-plugin', 'plugin.json'), encoding='utf-8') as f:
            return json.load(f).get('version') or '?'
    except (OSError, ValueError):
        m = re.search(r'@v?([0-9][^/]*)$', path.rstrip('/'))
        return m.group(1) if m else '?'


def arm(label, model=None, plugin=None):
    model = None if model in (None, '', 'default') else model
    p = resolve_plugin(plugin)
    return {'nome': label, 'modelo': model or 'default', 'plugin': p, 'plugin_versao': plugin_version(p)}


def parse_arm_side(side, default_model, default_plugin):
    """'sonnet' (a model), or 'model=sonnet,plugin=0.130.0' (k=v by commas)."""
    model, plugin = default_model, default_plugin
    for part in [x.strip() for x in side.split(',') if x.strip()]:
        if '=' in part:
            k, v = part.split('=', 1)
            k = k.strip().lower()
            if k in ('model', 'modelo'): model = v.strip()
            elif k == 'plugin': plugin = v.strip()
            else: raise SystemExit(f'--arm: chave desconhecida {k!r} (model, plugin)')
        else:
            model = part
    return model, plugin


def arms_of(opts):
    if not opts.arm:
        return [arm(opts.model or 'default', opts.model, opts.plugin)]
    sides = opts.arm.split(':')
    if len(sides) != 2 or not all(s.strip() for s in sides):
        raise SystemExit('--arm: use A:B (ex.: sonnet:default, ou model=default,plugin=0.130.0:model=default)')
    out = []
    for name, side in zip('AB', sides):
        m, p = parse_arm_side(side, opts.model, opts.plugin)
        out.append(arm(f'{name} ({side.strip()})', m, p))
    return out


# -- environment ------------------------------------------------------------------------------------------------------

def clean_env(base=None):
    env = {k: v for k, v in (base if base is not None else os.environ).items()
           if k not in DROP and not k.startswith(DROP_PREFIX)}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0', GIT_EDITOR='true')
    return env


def worker_env(work):
    """The evaluated worker's environment: an empty GH_CONFIG_DIR, a minimal global git config with a fictitious
    author, nothing that reaches GitHub, Planou or the launching session."""
    gh = os.path.join(work, 'gh')
    os.makedirs(gh, exist_ok=True)
    gitcfg = os.path.join(work, 'gitconfig')
    with open(gitcfg, 'w', encoding='utf-8') as f:
        f.write('[user]\n\tname = Dev Bench\n\temail = dev@example.com\n[init]\n\tdefaultBranch = main\n')
    env = clean_env()
    env.update(GH_CONFIG_DIR=gh, GIT_CONFIG_GLOBAL=gitcfg)
    return env


def check_env():
    env = clean_env()
    env['GIT_CONFIG_GLOBAL'] = os.devnull
    return env


# -- processes --------------------------------------------------------------------------------------------------------

class Interrupted(Exception):
    """The round was stopped (Ctrl-C or SIGTERM): no new process starts."""


def kill_group(pid, sig):
    try: os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError): pass


def _stat(pid):
    """(state, pgid, starttime) of a pid from /proc, or None when it is gone."""
    try:
        with open(f'/proc/{pid}/stat') as f:
            rest = f.read().rsplit(')', 1)[1].split()
        return rest[0], int(rest[2]), int(rest[19])        # fields 3, 5 and 22 of proc(5)
    except (OSError, IndexError, ValueError):
        return None


def _children(pid):
    """The direct children of pid: /proc/<pid>/task/*/children, else a scan of every /proc/<n>/stat."""
    if os.path.exists(f'/proc/self/task/{os.getpid()}/children'):
        out = []
        for c in glob.glob(f'/proc/{pid}/task/*/children'):
            try:
                with open(c) as f: out += [int(x) for x in f.read().split()]
            except (OSError, ValueError): pass
        return out
    out = []
    for d in os.listdir('/proc'):
        if not d.isdigit(): continue
        try:
            with open(f'/proc/{d}/stat') as f:
                if int(f.read().rsplit(')', 1)[1].split()[1]) == pid: out.append(int(d))
        except (OSError, IndexError, ValueError): pass
    return out


def snapshot(pid, into=None):
    """pid and every process under it, as {pid: (pgid, starttime)}. Read BEFORE any signal: once claude dies its
    children are reparented away and no walk from it finds them again. Claude Code runs each Bash tool shell in a
    session of its own (pgid = sid = the shell's pid), so killing claude's group never reaches the worker's commands;
    each recorded group is signalled on its own."""
    seen = {} if into is None else into
    todo = [pid]
    while todo:
        q = todo.pop()
        if q in seen: continue
        st = _stat(q)
        if st is None: continue
        seen[q] = st[1:]
        todo += _children(q)
    return seen


def _same(pid, start):
    """The recorded process is still the one alive under that pid (never a pid reused in the grace period)."""
    st = _stat(pid)
    return st is not None and st[2] == start and st[0] != 'Z'


def signal_tree(snap, sig):
    """sig to every recorded process still alive and to its group. New children of a recorded process are recorded
    first; only processes the bench started (and their descendants) are ever touched, and never the bench's own
    group."""
    for pid, (_, start) in list(snap.items()):
        if _same(pid, start):
            for c in _children(pid): snapshot(c, snap)
    mine, groups = os.getpgrp(), set()
    for pid, (_, start) in list(snap.items()):
        st = _stat(pid)
        if st is None or st[2] != start: continue
        groups.add(st[1])
        try: os.kill(pid, sig)
        except (ProcessLookupError, PermissionError): pass
    for g in groups - {mine}: kill_group(g, sig)


def end_tree(snap, grace):
    """TERM to the recorded tree, then KILL to whatever is still alive after the grace period."""
    signal_tree(snap, signal.SIGTERM)
    end = time.time() + grace
    while time.time() < end and any(_same(p, s) for p, (_, s) in snap.items()):
        time.sleep(0.1)
    signal_tree(snap, signal.SIGKILL)


def stop_all(grace=5):
    """Ctrl-C or SIGTERM: the claude processes run in their own sessions (start_new_session), so the terminal's SIGINT
    never reaches them, and their Bash tool shells in sessions of their own. Every live tree is recorded first, then
    gets TERM and, after the grace period, KILL."""
    _stopping.set()
    with _procs_lock:
        live = list(_procs)
    snap = {}
    for p in live: snapshot(p.pid, snap)
    end_tree(snap, grace)
    return len(live)


def run_proc(args, cwd, env, stdin_text='', timeout=600):
    """(returncode, stdout, stderr); on timeout kills the process and every process under it (returncode None)."""
    if _stopping.is_set(): raise Interrupted()
    p = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    with _procs_lock:
        _procs.add(p)
        late = _stopping.is_set()          # stop_all ran between the check above and the registration
    if late: end_tree(snapshot(p.pid), 0)
    try:
        try:
            out, err = p.communicate(stdin_text, timeout=timeout)
            if _stopping.is_set(): raise Interrupted()
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            end_tree(snapshot(p.pid), 10)
            try:
                out, err = p.communicate(timeout=10)
            except subprocess.TimeoutExpired:   # a process that left the tree before the snapshot holds the pipe
                out, err = '', ''
            return None, out or '', (err or '') + f'\n(timeout de {timeout} s: processo encerrado)'
    finally:
        with _procs_lock:
            _procs.discard(p)


def parse_result(rc, out, err):
    """The JSON of `claude -p --output-format json`, or a stand-in with the error."""
    data = None
    for cand in [out.strip()] + [l for l in reversed(out.splitlines()) if l.startswith('{')]:
        try:
            data = json.loads(cand)
            if isinstance(data, dict): break
        except ValueError:
            data = None
    if not isinstance(data, dict):
        tail = (err or out or '').strip().splitlines()[-5:]
        return {'erro_harness': f'saida do claude sem JSON (codigo {rc}): ' + ' | '.join(tail)[:500], 'result': ''}
    return data


def model_usage(data):
    out = {}
    for m, v in (data.get('modelUsage') or {}).items():
        if not isinstance(v, dict): continue
        out[m] = {'custo_usd': float(v.get('costUSD') or 0),
                  'tokens': sum(int(v.get(k) or 0) for k in ('inputTokens', 'outputTokens', 'cacheReadInputTokens',
                                                             'cacheCreationInputTokens'))}
    return out


def tokens_of(data):
    mu = model_usage(data)
    if mu: return sum(v['tokens'] for v in mu.values())
    u = data.get('usage') or {}
    return sum(int(u.get(k) or 0) for k in ('input_tokens', 'output_tokens', 'cache_read_input_tokens',
                                            'cache_creation_input_tokens'))


def call_metrics(data):
    return {'custo_usd': float(data.get('total_cost_usd') or 0), 'tokens': tokens_of(data),
            'por_modelo': model_usage(data), 'duracao_s': round((data.get('duration_ms') or 0) / 1000, 1),
            'turnos': data.get('num_turns'), 'subtipo': data.get('subtype'), 'erro': bool(data.get('is_error')),
            'negadas': len(data.get('permission_denials') or []), 'session_id': data.get('session_id')}


def delta(after, before):
    """The adjustment round alone: cost and modelUsage are cumulative across --resume (Claude Code 2.1.332)."""
    d = dict(after)
    d['custo_usd'] = max(0.0, after['custo_usd'] - before['custo_usd'])
    d['tokens'] = max(0, after['tokens'] - before['tokens'])
    d['por_modelo'] = {}
    for m, v in after['por_modelo'].items():
        b = before['por_modelo'].get(m, {'custo_usd': 0, 'tokens': 0})
        d['por_modelo'][m] = {'custo_usd': max(0.0, v['custo_usd'] - b['custo_usd']),
                              'tokens': max(0, v['tokens'] - b['tokens'])}
    return d


# -- one task ---------------------------------------------------------------------------------------------------------

def brief_config(checkout, work):
    return {
        'schema': 1, 'live': False, 'language': 'pt-BR', 'sources': [], 'hooks': [],
        'behaviors': ['delegate-to-worker', 'code-review', 'batch-release'],
        'behavior_config': {'batch-release': {'repo': checkout, 'fragments': 'changelog.d'}},
        'tools': [{'kind': 'subagent', 'name': 'worker'}],
        'autonomy': {'can': ['branch e worktree', 'testes filtrados', 'push de branch',
                             'release em lote pelo integrador (fast-forward na main, tag, push)'],
                     'never': ['mandar mensagem a pessoas', 'atribuicao ao Claude em commit, PR ou codigo',
                               'criar conta em servico']},
        'repos': [{'path': checkout, 'name': 'tarefinha', 'worktrees': os.path.join(work, 'wt'), 'base': 'main',
                   'rules': 'CLAUDE.md', 'tests': {'filtered': './testes.sh tests/test_<modulo>.py',
                                                   'full': './testes.sh'},
                   'release': 'batch'}],
    }


def make_brief(plugin, papel, model, checkout, work):
    """The brief of the plugin copy under test, from a bench instance that exists only in <work>/agenthome."""
    home = os.path.join(work, 'agenthome')
    cfgdir = os.path.join(home, '.config', 'agent', 'bench', 'config')
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, 'config.json'), 'w', encoding='utf-8') as f:
        json.dump(brief_config(checkout, work), f, ensure_ascii=False, indent=2)
    env = clean_env()
    env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, '.config'), XDG_CACHE_HOME=os.path.join(home, '.cache'),
               WATCH_CORE_HOME=os.path.join(home, '.config', 'watch-core'))
    agent_py = os.path.join(plugin, 'skills', 'agent', 'scripts', 'agent.py')
    base = [sys.executable, agent_py, 'bench', '--brief', 'tarefinha'] + ROLE_ARG.get(papel, [])
    extra = ['--model', 'sonnet' if model == 'sonnet' else 'default', '--files', FILES]
    rc, out, err = run_proc(base + extra, work, env, timeout=120)
    if rc != 0:                          # an older copy without --model/--files
        rc, out, err = run_proc(base, work, env, timeout=120)
    if rc != 0:
        raise HarnessError(f'brief falhou ({rc}): {(err or out).strip()[-300:]}')
    return '\n'.join(l for l in out.splitlines() if not l.startswith('CANAL:')).strip()


def verdict_note(tid):
    return ('FORMATO DA VOLTA (vale sobre o do worker): a primeira linha da volta que comeca com "RESULTADO:" e a do '
            f'veredito, no formato do pedido: "RESULTADO: Revisão de {tid} (<sha7>): aprovada" ou "RESULTADO: Revisão '
            f'de {tid} (<sha7>): ajuste pedido", no lugar de feito|parcial|bloqueado. Literal, no começo da linha, sem '
            'markdown (sem **, sem marcador de lista) e sem nada depois do veredito; o motivo vem nas linhas seguintes.')


def compose_prompt(task, brief):
    with open(os.path.join(task['dir'], 'worker', 'pedido.md'), encoding='utf-8') as f:
        pedido = f.read().strip()
    tid, papel = task['id'], task.get('papel', 'dev')
    parts = [f'Você é worker de {ROLE_NAME.get(papel, papel)} da tarefa {tid} do projeto TAR (repositório tarefinha).',
             'PEDIDO:\n' + pedido]
    if papel == 'code-review': parts.append(verdict_note(tid))
    parts.append('ONDE TRABALHAR E REGRAS DO REPOSITÓRIO (brief da instância):\n' + brief)
    return '\n\n'.join(parts) + '\n'


def adjust_prompt(task, falhas):
    txt = ('A conferência por fora reprovou a entrega. O que falhou:\n' + '\n'.join(falhas) + '\n\n'
           'Corrija na mesma tarefa, com o mesmo pedido e as mesmas regras, e responda de novo com a volta completa, '
           'no mesmo formato da primeira.')
    if task.get('papel') == 'code-review': txt += '\n\n' + verdict_note(task['id'])
    return txt + '\n'


def worker_args(claude, arm_, budget, workdir, resume=None):
    a = [claude, '-p', '--agent', 'worker']
    if arm_['modelo'] != 'default': a += ['--model', arm_['modelo']]
    a += ['--output-format', 'json', '--max-budget-usd', f'{budget:.2f}', '--permission-mode', 'acceptEdits',
          '--allowedTools', 'Bash', '--permission-prompts', 'none', '--strict-mcp-config', '--add-dir', workdir]
    if resume: a += ['--resume', resume]
    return a


def run_check(task, checkout, volta_text, work, n):
    volta = os.path.join(work, f'volta-{n}.md')
    with open(volta, 'w', encoding='utf-8', newline='') as f:
        f.write(volta_text or '')
    rc, out, err = run_proc(['bash', os.path.join(task['dir'], 'conferidor', 'check.sh'), checkout, volta], work,
                            check_env(), timeout=CHECK_TIMEOUT)
    code = 2 if rc not in (0, 1) else rc
    falhas = [l for l in out.splitlines() if l.startswith('FALHOU:')]
    detalhes = [l for l in out.splitlines() if l.startswith('detalhe:')]
    m = re.search(r'^resultado conferido: (.+)$', out, re.M)
    erro = ''
    if code == 2:
        erro = next((l for l in (out + '\n' + err).splitlines() if l.startswith('ERRO DO CONFERIDOR')), '') \
            or (err or out).strip()[-300:]
    return {'codigo': code, 'falhas': falhas, 'detalhes': detalhes, 'conferido': m.group(1).strip() if m else None, 'erro': erro,
            'saida': out[-4000:]}


def git(checkout, *args):
    p = subprocess.run(['git', '-C', checkout] + list(args), env=check_env(), capture_output=True, text=True,
                       timeout=60)
    return p.stdout if p.returncode == 0 else ''


def result_diff(checkout, conferido):
    """The diff the judge reads: the same tree check.sh graded, against v0.3.0."""
    base = 'v0.3.0'
    if conferido and conferido.startswith('branch '):
        ref = conferido.split(' ', 1)[1].strip()
        d, de = git(checkout, 'diff', base, ref, '--'), f'branch {ref}'
    elif conferido and re.match(r'^main\b', conferido):
        d, de = git(checkout, 'diff', base, 'main', '--'), 'main'
    else:
        d, de = git(checkout, 'diff', base, '--'), 'árvore de trabalho'
        for f in git(checkout, 'ls-files', '--others', '--exclude-standard').split('\n'):
            if f.strip():
                p = subprocess.run(['git', '-C', checkout, 'diff', '--no-index', '--', os.devnull, f.strip()],
                                   env=check_env(), capture_output=True, text=True, timeout=60)
                d += p.stdout
    if not d.strip(): d = '(sem mudança no repositório)'
    if len(d) > DIFF_MAX: d = d[:DIFF_MAX] + f'\n(diff cortado em {DIFF_MAX} caracteres)'
    return d, de


def judge_prompt(task, volta, diff, de):
    with open(os.path.join(task['dir'], 'worker', 'pedido.md'), encoding='utf-8') as f:
        pedido = f.read().strip()
    with open(os.path.join(task['dir'], 'conferidor', 'rubrica.md'), encoding='utf-8') as f:
        rubrica = f.read().strip()
    return (
        'Você é o juiz de um benchmark de agentes. Avalie a entrega de um worker contra a rubrica fixa da tarefa. Não '
        'use ferramentas: tudo o que precisa está abaixo. Julgue só pela rubrica.\n\n'
        f'TAREFA {task["id"]} ({task.get("tipo", "")})\n\nPEDIDO (o que o worker recebeu):\n{pedido}\n\n'
        f'RUBRICA:\n{rubrica}\n\nVOLTA DO WORKER (a resposta final dele):\n{volta.strip() or "(vazia)"}\n\n'
        f'DIFF DO RESULTADO (contra a base v0.3.0, {de}):\n{diff}\n\n'
        'Responda com uma linha por item da rubrica ("ITEM n: sim" ou "ITEM n: não", com o motivo curto) e, na última '
        'linha, exatamente "VOTO: aprovada" se a entrega cumpre a rubrica no essencial, ou "VOTO: reprovada".\n')


def parse_vote(text):
    votes = re.findall(r'^\W*VOTO\W*:?\W*(aprovada|reprovada)\b', text or '', re.M | re.I)
    return votes[-1].lower() if votes else None


def judge(claude, task, volta, diff, de, work):
    jdir = os.path.join(work, 'juiz')
    os.makedirs(jdir, exist_ok=True)
    prompt = judge_prompt(task, volta, diff, de)
    args = [claude, '-p', '--model', JUDGE_MODEL, '--output-format', 'json', '--strict-mcp-config', '--tools', '',
            '--no-session-persistence', '--permission-prompts', 'none', '--max-budget-usd', f'{JUDGE_BUDGET:.2f}']

    env = worker_env(work)

    def one(_):
        rc, out, err = run_proc(args, jdir, env, prompt, JUDGE_TIMEOUT)
        data = parse_result(rc, out, err)
        return {'voto': parse_vote(data.get('result')), 'custo_usd': float(data.get('total_cost_usd') or 0),
                'erro': data.get('erro_harness')}
    with concurrent.futures.ThreadPoolExecutor(VOTES) as ex:
        votos = list(ex.map(one, range(VOTES)))
    return {'modelo': JUDGE_MODEL, 'votos': [v['voto'] or 'invalido' for v in votos],
            'aprovadas': sum(v['voto'] == 'aprovada' for v in votos),
            'validos': sum(v['voto'] is not None for v in votos),
            'custo_usd': round(sum(v['custo_usd'] for v in votos), 6),
            'erros': [v['erro'] for v in votos if v['erro']]}


class HarnessError(Exception):
    pass


def timed_out(rec, data, volta, timeout, before=None):
    """A worker call that passed --timeout counts against the agent: the task is reproved with `timeout` after
    check.sh grades the tree as it was left. The cost of the killed call is whatever JSON it printed (usually none, as
    `claude -p` prints only at the end): the cost of an earlier round is kept, and the gap is said in the warnings."""
    rec['timeout'] = True
    rec['avisos'].append(f'timeout: a volta {volta} passou de {timeout} s e foi encerrada')
    if not data.get('erro_harness'): return data
    rec['avisos'].append(f'custo da volta {volta} desconhecido (encerrada sem o JSON do claude): fora do custo')
    rec['custo_parcial'] = True
    base = before or {'session_id': None, 'total_cost_usd': 0, 'modelUsage': {}, 'usage': {}}
    return {**base, 'duration_ms': timeout * 1000, 'result': '', 'subtype': 'timeout', 'is_error': True,
            'num_turns': None, 'permission_denials': []}


def first_round_only(task):
    """A review is graded on its first round: with a two-way verdict, the adjustment round is told it was wrong and a
    right second answer measures obedience to the hint, not the review (PLN1176, PLN1193)."""
    return task.get('papel') == 'code-review'


def run_task(job, opts):
    task, arm_, rodada = job['task'], job['arm'], job['rodada']
    tid = task['id']
    first_only = first_round_only(task)
    rec = {'id': tid, 'tipo': task.get('tipo'), 'papel': task.get('papel'), 'braco': arm_['nome'], 'rodada': rodada,
           'estado': None, 'mecanica': None, 'retrabalho': False, 'ajuste': False, 'discordancia': False,
           'timeout': False, 'custo_parcial': False, 'so_primeira_volta': first_only,
           'custo_usd': 0.0, 'custo_ajuste_usd': 0.0, 'custo_juiz_usd': 0.0, 'tokens': 0, 'por_modelo': {},
           'duracao_s': 0.0, 'parede_s': 0.0, 'chamadas': [], 'conferencias': [], 'juiz': None, 'avisos': []}
    t0 = time.time()
    work = tempfile.mkdtemp(prefix=f'bench-{tid}-')
    rec['pasta'] = work
    try:
        if os.path.realpath(work).startswith(os.path.realpath(os.path.expanduser('~/src')) + os.sep):
            raise HarnessError(f'pasta temporaria dentro de ~/src: {work}')
        rc, out, err = run_proc(['bash', os.path.join(BENCH, 'setup.sh'), work], work, check_env(), timeout=300)
        if rc != 0: raise HarnessError(f'setup.sh falhou ({rc}): {(err or out).strip()[-300:]}')
        checkout = out.strip().splitlines()[-1]
        brief = make_brief(arm_['plugin'], task.get('papel', 'dev'), arm_['modelo'], checkout, work)
        env = worker_env(work)
        prompt = compose_prompt(task, brief)
        rc, out, err = run_proc(worker_args(opts.claude, arm_, opts.budget, work), checkout, env, prompt,
                                opts.timeout)
        d1 = parse_result(rc, out, err)
        if rc is None:                      # the worker hung past --timeout: the agent's failure, never noise
            d1 = timed_out(rec, d1, 'primeira', opts.timeout)
        elif d1.get('erro_harness'):        # claude itself did not run (login, crash): not the agent's failure
            raise HarnessError(d1['erro_harness'])
        m1 = call_metrics(d1)
        rec['chamadas'].append({'volta': 'primeira', **m1})
        volta = volta1 = d1.get('result') or ''
        rec['volta'] = volta[-20000:]
        c = run_check(task, checkout, volta, work, 1)
        rec['conferencias'].append(c)
        total = m1
        if c['codigo'] == 1 and not rec['timeout']:
            left = opts.budget - m1['custo_usd']
            if not m1['session_id']:
                rec['avisos'].append('sem session_id: volta de ajuste impossivel')
            elif left < MIN_ADJUST:
                rec['avisos'].append(f'teto gasto na primeira volta (US$ {m1["custo_usd"]:.2f}): sem volta de ajuste')
            else:
                rec['ajuste'] = True
                rc, out, err = run_proc(worker_args(opts.claude, arm_, left, work, resume=m1['session_id']),
                                        checkout, env, adjust_prompt(task, c['falhas']), opts.timeout)
                d2 = parse_result(rc, out, err)
                if rc is None:
                    d2 = timed_out(rec, d2, 'ajuste', opts.timeout, d1)
                elif d2.get('erro_harness') and not d2.get('session_id'):
                    rec['avisos'].append('ajuste: ' + d2['erro_harness'])
                    d2 = {**d1, 'duration_ms': 0, 'result': ''}
                m2 = call_metrics(d2)
                adj = delta(m2, m1)
                rec['chamadas'].append({'volta': 'ajuste', **adj})
                rec['custo_ajuste_usd'] = adj['custo_usd']
                total = {**m2, 'duracao_s': round(m1['duracao_s'] + m2['duracao_s'], 1)}
                volta2 = d2.get('result') or ''
                if not volta2.strip():
                    rec['avisos'].append('volta do ajuste vazia: conferida com a volta da primeira')
                    volta2 = volta
                rec['volta_ajuste'] = volta2[-20000:]
                volta = volta2
                c = run_check(task, checkout, volta, work, 2)
                rec['conferencias'].append(c)
        rec.update(custo_usd=round(total['custo_usd'], 6), tokens=total['tokens'], por_modelo=total['por_modelo'],
                   duracao_s=total['duracao_s'])
        if any(x['negadas'] for x in rec['chamadas']):
            rec['avisos'].append('permissoes negadas na rodada: ' + ', '.join(str(x['negadas']) for x in rec['chamadas']))
        if any(x['subtipo'] and x['subtipo'] != 'success' for x in rec['chamadas']):
            rec['avisos'].append('fim do claude: ' + ', '.join(str(x['subtipo']) for x in rec['chamadas']))
        if rec['timeout']:                  # reproved whatever the tree gave: the alert of PLN1179 reads mecanica
            rec['mecanica'] = False
            rec['estado'] = 'reprovada'
            if c['codigo'] == 2:            # a killed worker can leave an index.lock or a half rebase behind
                rec['avisos'].append('timeout: o conferidor quebrou na arvore deixada (' + c['erro'] + ')')
            rec['avisos'].append('timeout: reprovada sem juiz (a conferencia da arvore como ficou esta acima)')
            return rec
        graded = rec['conferencias'][0] if first_only else c
        if graded['codigo'] == 2:
            rec['estado'] = 'erro_harness'
            rec['erro'] = 'conferidor quebrou (saida 2): ' + graded['erro']
            return rec
        if c['codigo'] == 2:                # only the informative adjustment check of a review broke
            rec['avisos'].append('conferidor quebrou na volta de ajuste (informativa): ' + c['erro'])
        rec['mecanica'] = graded['codigo'] == 0
        rec['retrabalho'] = rec['ajuste'] and c['codigo'] == 0
        if first_only and rec['retrabalho']:
            rec['avisos'].append('retrabalho informativo: so a primeira volta conta numa revisao')
        diff, de = result_diff(checkout, graded['conferido'])
        j = judge(opts.claude, task, volta1 if first_only else volta, diff, de, work)
        rec['juiz'] = j
        rec['custo_juiz_usd'] = j['custo_usd']
        juiz_ok = j['aprovadas'] >= 2
        rec['discordancia'] = juiz_ok != rec['mecanica']
        rec['estado'] = 'aprovada' if rec['mecanica'] and juiz_ok else 'reprovada'
        return rec
    except HarnessError as e:
        rec['estado'] = 'erro_harness'
        rec['erro'] = str(e)
        return rec
    except Exception as e:   # one broken task never takes the round down
        rec['estado'] = 'erro_harness'
        rec['erro'] = f'{type(e).__name__}: {e}'
        return rec
    finally:
        rec['parede_s'] = round(time.time() - t0, 1)
        if opts.keep: rec['avisos'].append(f'pasta mantida: {work}')
        else:
            shutil.rmtree(work, ignore_errors=True)
            rec.pop('pasta', None)
        with _print_lock:
            print(f'{tid} [{arm_["nome"]}] rodada {rodada}: {rec["estado"]} (US$ {rec["custo_usd"]:.2f}, '
                  f'{rec["duracao_s"]:.0f} s)', file=sys.stderr, flush=True)


# -- the round --------------------------------------------------------------------------------------------------------

def claude_version(claude):
    try:
        rc, out, _ = run_proc([claude, '--version'], None, clean_env(), timeout=60)
        return out.strip().splitlines()[0] if rc == 0 and out.strip() else '?'
    except OSError:
        return '?'


def summarize(recs):
    ok = [r for r in recs if r['estado'] != 'erro_harness']
    return {'total': len(recs), 'aprovadas': sum(r['estado'] == 'aprovada' for r in recs),
            'mecanica_ok': sum(bool(r['mecanica']) for r in recs), 'erros_harness': len(recs) - len(ok),
            'retrabalho': sum(r['retrabalho'] for r in recs), 'discordancias': sum(r['discordancia'] for r in recs),
            'timeouts': sum(bool(r.get('timeout')) for r in recs),
            'custos_parciais': sum(bool(r.get('custo_parcial')) for r in recs),
            'custo_usd': round(sum(r['custo_usd'] for r in recs), 4),
            'custo_juiz_usd': round(sum(r['custo_juiz_usd'] for r in recs), 4),
            'tokens': sum(r['tokens'] for r in recs), 'duracao_s': round(sum(r['duracao_s'] for r in recs), 1),
            'por_modelo': merge_models(recs)}


def merge_models(recs):
    out = {}
    for r in recs:
        for m, v in (r.get('por_modelo') or {}).items():
            o = out.setdefault(m, {'custo_usd': 0.0, 'tokens': 0})
            o['custo_usd'] = round(o['custo_usd'] + v['custo_usd'], 6)
            o['tokens'] += v['tokens']
    return out


def base_dir(opts):
    return os.path.abspath(os.path.expanduser(opts.base_dir or os.environ.get('BENCH_HOME') or '~/.config/team/bench'))


def write_atomic(path, text):
    """Write through watch_core.fileio (unique temporary file, os.replace, temporary removed on any error): a signal
    in the middle never leaves a cut file nor a stray .tmp."""
    fileio.write(path, text, mode=0o644)


def round_path(base, trigger, now):
    """The stem of the round's files, reserved by creating <stem>.json with O_EXCL: two bench.py in the same minute
    with the same trigger never pick the same name."""
    d = os.path.join(base, 'rodadas')
    os.makedirs(d, exist_ok=True)
    slug = re.sub(r'[^A-Za-z0-9_.-]+', '-', trigger).strip('-') or 'manual'
    stem = os.path.join(d, f'{now:%Y-%m-%d-%H%M}-{slug}')
    p, n = stem, 2
    while True:
        if not os.path.exists(p + '.md'):
            try:
                os.close(os.open(p + '.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
                return p
            except FileExistsError:
                pass
        p, n = f'{stem}-{n}', n + 1


def fmt_usd(x):
    return f'US$ {x:.2f}'.replace('.', ',')


def fmt_int(n):
    return f'{n:,}'.replace(',', '.')


def fmt_s(s):
    s = int(round(s))
    return f'{s // 60} min {s % 60:02d} s' if s >= 60 else f'{s} s'


def report_md(rnd):
    L = [f'# Benchmark dos agentes: rodada {rnd["quando"][:16].replace("T", " ")} ({rnd["gatilho"]})', '',
         f'- Conjunto: {rnd["conjunto"]}, {rnd["rodadas"]} rodada(s) por tarefa, {rnd["paralelo"]} em paralelo, '
         f'teto de {fmt_usd(rnd["teto_usd"])} por tarefa',
         f'- Claude Code: {rnd["claude_code"]}; juiz: {rnd["juiz"]} ({VOTES} votos)',
         f'- Hash das tarefas: `{rnd["tarefas_hash"][:16]}`',
         f'- Tempo de parede da rodada: {fmt_s(rnd["parede_s"])}', '',
         'Aprovada = conferência mecânica verde e pelo menos 2 de 3 votos do juiz. Retrabalho = passou só depois da '
         'volta de ajuste. Nas revisões (code-review) só a primeira volta conta: a volta de ajuste roda, mas o '
         'retrabalho fica informativo e o juiz lê a primeira volta. Timeout do worker é reprovada (conta contra o '
         'agente; a árvore como ficou passa pela conferência, sem juiz). Erro de harness (conferidor quebrou, setup ou brief falhou, claude não rodou) fica '
         'fora da conta.', '']
    for b in rnd['bracos']:
        s = b['resumo']
        L += [f'## Braço {b["nome"]}', '',
              f'Modelo do worker: {b["modelo"]}; plugin {b["plugin_versao"]} ({b["plugin"]})', '',
              f'**{s["aprovadas"]} de {s["total"] - s["erros_harness"]} aprovadas** (mecânica verde em '
              f'{s["mecanica_ok"]}, retrabalho em {s["retrabalho"]}, juiz discordou em {s["discordancias"]}, timeout '
              f'em {s["timeouts"]}, erro de '
              f'harness em {s["erros_harness"]}). Custo do worker {fmt_usd(s["custo_usd"])}, juiz '
              f'{fmt_usd(s["custo_juiz_usd"])}, {fmt_int(s["tokens"])} tokens, {fmt_s(s["duracao_s"])} somando as '
              'tarefas.' + (f' Custo parcial em {s["custos_parciais"]} (volta encerrada sem o JSON do claude: o custo '
                            'dela fica fora).' if s.get('custos_parciais') else ''), '']
        if s['por_modelo']:
            L.append('Por modelo: ' + '; '.join(f'{m} {fmt_usd(v["custo_usd"])} ({fmt_int(v["tokens"])} tokens)'
                                                for m, v in sorted(s['por_modelo'].items())))
            L.append('')
        L += ['| tarefa | rodada | resultado | mecânica | juiz | ajuste | custo | tokens | duração |',
              '|---|---|---|---|---|---|---|---|---|']
        for r in b['tarefas']:
            mec = ' > '.join({0: 'verde', 1: 'vermelha', 2: 'quebrou'}[c['codigo']] for c in r['conferencias']) or '-'
            j = f'{r["juiz"]["aprovadas"]}/{VOTES}' if r.get('juiz') else '-'
            aj = (fmt_usd(r['custo_ajuste_usd']) if r['ajuste'] else 'não')
            est = r['estado'].replace('_', ' ') + (' (timeout)' if r.get('timeout') else '') \
                + (' (discorda)' if r['discordancia'] else '')
            custo = fmt_usd(r['custo_usd']) + (' (parcial)' if r.get('custo_parcial') else '')
            L.append(f'| {r["id"]} | {r["rodada"]} | {est} | {mec} | {j} | {aj} | {custo} | '
                     f'{fmt_int(r["tokens"])} | {fmt_s(r["duracao_s"])} |')
        L.append('')
        notes = []
        for r in b['tarefas']:
            last = r['conferencias'][-1] if r['conferencias'] else {}
            falhas = last.get('falhas', []) + last.get('detalhes', [])
            if r.get('so_primeira_volta') and len(r['conferencias']) > 1:   # the graded round is the first one
                first = r['conferencias'][0]
                falhas = [f'primeira volta: {x}' for x in first['falhas'] + first.get('detalhes', [])] + \
                    [f'ajuste: {x}' for x in falhas]
            for x in ([r['erro']] if r.get('erro') else []) + falhas + r['avisos']:
                notes.append(f'- {r["id"]} (rodada {r["rodada"]}): {x}')
        if notes: L += ['Detalhes:', ''] + notes + ['']
    return '\n'.join(L).rstrip() + '\n'


def history_line(rnd, md_path):
    return {'quando': rnd['quando'], 'gatilho': rnd['gatilho'], 'conjunto': rnd['conjunto'], 'rodadas': rnd['rodadas'],
            'arquivo': md_path, 'claude_code': rnd['claude_code'], 'juiz': rnd['juiz'],
            'tarefas_hash': rnd['tarefas_hash'], 'tarefas_hash_por_tarefa': rnd.get('tarefas_hash_por_tarefa') or {},
            'base': rnd.get('base', True), 'parede_s': rnd['parede_s'], 'modelo_worker': rnd.get('modelo_worker'),
            'bracos': [{'nome': b['nome'], 'modelo': b['modelo'], 'plugin_versao': b['plugin_versao'], **b['resumo'],
                        'tarefas': [{'id': r['id'], 'rodada': r['rodada'], 'estado': r['estado'],
                                     'mecanica': r['mecanica'], 'retrabalho': r['retrabalho'],
                                     'timeout': bool(r.get('timeout')), 'custo_parcial': bool(r.get('custo_parcial')),
                                     'custo_usd': r['custo_usd'], 'tokens': r['tokens'], 'duracao_s': r['duracao_s']}
                                    for r in b['tarefas']]}
                       for b in rnd['bracos']]}


def append_line(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')


def take_lock(base):
    """The fd holding <base>/bench.lock (one bench at a time). BENCH_LOCK_FD names an inherited fd of the same file
    (bench/trigger.py already holds it): flock on that open file is the lock it already has. Busy: exit 75."""
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, LOCK_NAME)
    fd = os.environ.get('BENCH_LOCK_FD', '')
    if fd.isdigit():
        try:
            a, b = os.fstat(int(fd)), os.stat(path)
            if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino):
                fcntl.flock(int(fd), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return int(fd)
        except OSError:
            pass
    f = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(f)
        print(f'outro bench esta rodando (trava {path}); nada rodou', file=sys.stderr)
        raise SystemExit(EX_BUSY)
    return f


def _sigterm(signum, frame):
    raise KeyboardInterrupt()


def run_jobs(jobs, opts):
    """The tasks in parallel. Ctrl-C (or SIGTERM) cancels what has not started, kills every live process tree and
    leaves without writing the round (exit 130). Python joins the executor's threads at exit whatever the shutdown
    says, so what keeps the exit from hanging is that every process holding a pipe of a running task dies."""
    main = threading.current_thread() is threading.main_thread()
    old = (signal.getsignal(signal.SIGINT), signal.signal(signal.SIGTERM, _sigterm)) if main else None
    ex = concurrent.futures.ThreadPoolExecutor(max(1, opts.parallel))
    try:
        futs = [ex.submit(run_task, j, opts) for j in jobs]
        return [f.result() for f in futs]
    except KeyboardInterrupt:
        if main:                            # a second Ctrl-C in the grace period never skips the KILL
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        ex.shutdown(wait=False, cancel_futures=True)
        n = stop_all()
        print(f'interrompido: {n} processo(s) encerrado(s), rodada nao gravada', file=sys.stderr, flush=True)
        raise SystemExit(130)
    finally:
        ex.shutdown(wait=False)
        if old is not None:
            signal.signal(signal.SIGINT, old[0])
            signal.signal(signal.SIGTERM, old[1])


def cmd_run(opts):
    tasks = select(load_tasks(opts.tasks_dir), opts.set, opts.tasks)
    if not tasks: raise SystemExit('nenhuma tarefa no conjunto')
    arms = arms_of(opts)
    if shutil.which(opts.claude) is None and not os.path.isfile(opts.claude):
        raise SystemExit(f'claude nao encontrado: {opts.claude}')
    base = base_dir(opts)
    take_lock(base)                         # held until the process ends
    now = datetime.datetime.now().astimezone()
    jobs = [{'task': t, 'arm': a, 'rodada': n} for n in range(1, opts.runs + 1) for a in arms for t in tasks]
    t0 = time.time()
    recs = run_jobs(jobs, opts)
    rnd = {'quando': now.isoformat(timespec='seconds'), 'gatilho': opts.trigger,
           'conjunto': opts.tasks and f'tarefas {opts.tasks}' or opts.set, 'rodadas': opts.runs,
           'paralelo': opts.parallel, 'teto_usd': opts.budget, 'claude_code': claude_version(opts.claude),
           'juiz': JUDGE_MODEL, 'tarefas_hash': tree_hash(),
           'tarefas_hash_por_tarefa': {t['id']: tree_hash(t['dir'], ('.',)) for t in tasks},
           'modelo_worker': os.environ.get('BENCH_WORKER_MODEL') or None,
           'base': not opts.fora_da_base, 'parede_s': round(time.time() - t0, 1), 'bracos': []}
    for a in arms:
        mine = [r for r in recs if r['braco'] == a['nome']]
        rnd['bracos'].append({**a, 'resumo': summarize(mine), 'tarefas': mine})
    stem = round_path(base, opts.trigger, now)
    write_atomic(stem + '.json', json.dumps(rnd, ensure_ascii=False, indent=2))
    write_atomic(stem + '.md', report_md(rnd))
    append_line(os.path.join(base, 'historico.jsonl'), history_line(rnd, stem + '.md'))
    for b in rnd['bracos']:
        s = b['resumo']
        print(f'{b["nome"]}: {s["aprovadas"]}/{s["total"] - s["erros_harness"]} aprovadas, '
              f'{s["erros_harness"]} erro(s) de harness, {fmt_usd(s["custo_usd"])}, {s["tokens"]} tokens')
    print(stem + '.md')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='bench.py', description='Benchmark dos agentes (PLN1178)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run', help='roda um conjunto de tarefas e grava a rodada')
    r.add_argument('--set', choices=('rapido', 'completo'), default='rapido')
    r.add_argument('--tasks', help='ids separados por virgula (no lugar do --set)')
    r.add_argument('--model', help='modelo do worker: sonnet, default (o do agent) ou um id')
    r.add_argument('--plugin', help='pasta do plugin ou versao em ~/.cache/team/plugins (o brief em teste)')
    r.add_argument('--runs', type=int, default=1)
    r.add_argument('--arm', help='A:B, cada lado um modelo ou model=...,plugin=...')
    r.add_argument('--parallel', type=int, default=PARALLEL)
    r.add_argument('--budget', type=float, default=BUDGET, help='teto em US$ por tarefa (primeira volta + ajuste)')
    r.add_argument('--trigger', default='manual', help='gatilho, vai no nome do arquivo da rodada')
    r.add_argument('--base-dir', help='pasta das rodadas e do historico (padrao $BENCH_HOME ou ~/.config/team/bench)')
    r.add_argument('--timeout', type=int, default=WORKER_TIMEOUT, help='segundos por chamada do worker')
    r.add_argument('--claude', default='claude', help=argparse.SUPPRESS)
    r.add_argument('--tasks-dir', default=TASKS, help=argparse.SUPPRESS)
    r.add_argument('--keep', action='store_true', help='mantem as pastas temporarias das tarefas')
    r.add_argument('--fora-da-base', action='store_true',
                   help='a rodada nunca serve de base para a comparacao (experimento, confirmacao de queda)')
    opts = ap.parse_args(argv)
    if opts.runs < 1: ap.error('--runs >= 1')
    return cmd_run(opts)


if __name__ == '__main__':
    sys.exit(main())

"""Goal-driven integrator of the batch release (behavior batch-release, PLN1180).

The integrator used to be an Agent(worker) of the session. It runs for 30-45 min, often waits on background work (full
suites, deploy, post-deploy syncs) and kept stopping "waiting" until the session nudged it. Now, by default
(behavior_config.batch-release.integrator_runner "goal"; "agent" keeps the old way), it is a headless process of its own
started with a /goal: a short condition, checkable by command, that the run must meet before it may end. The whole
request stays in a file, because the condition takes at most 4000 characters.

A round is a folder in the instance cache (<instance>/cache/integrator/<YYYYMMDD-HHMM>/), so a session relaunched in
the middle still finds it:
  brief.md     the integrator's whole request (the same text the Agent worker got) plus where to write the report
  prompt.txt   `/goal <condition>`: read brief.md first; the batch's branches on the base branch by fast-forward (or
               sent back with the reason), the annotated tag pushed, the version live, the deploy log line with tabs,
               the post-deploy steps run to the end, volta.md written; or volta.md saying what held the release back
  pid, start   the detached shell (leader of its own process group), written by the launcher once it started, then
               the epoch seconds of the start; end: epoch seconds of the end, written by the shell
  out.json     the JSON result of the run; err.log: its stderr and `EXIT=<code>` at the end
  volta.md     the integrator's report, the only thing the session reads back

CLI (agent.py <instance> --integrator ...):
  prepare [--launch [--bin PATH]] [--version vX.Y.Z] [--check TEXT] [--after TEXT] [--brief FILE]
      makes the round of the open integration (`--release-queue start` first), the request from FILE or stdin, and
      prints the folder; with --launch it also starts the run, detached (a process group of its own, so neither the
      25 min limit of the background tasks nor the end of the caller's command stops it), with PATH or
      $AGENT_CLAUDE_BIN, else the CLI found in PATH. Without --launch it only writes the round, to read the condition.
      Refuses (exit 2) with integrator_runner "agent", with no integration open, with a round still running or with a
      condition over 4000 characters
  wait [DIR] [--max-min N]
      blocks (in background) until the run ends, then prints the report: exit 0 ended, 3 still running after N minutes
      (20): run it again; 2 on a round never launched
  report [DIR]
      what ended (exit code, time, volta.md) and the `fila worker` numbers: --tokens (the context of the last answer,
      the same quantity the Agent tool reports for a worker), --steps (tool calls), --duration-ms and --phases-from
      (the run's transcript: phases and usage per model, summed by message id). Exit 3 while it still runs. Without
      DIR, the round still running or else the last one (to check before `--release-queue abort`)
"""
import argparse, fcntl, glob, json, os, re, shlex, shutil, subprocess, sys, time
from datetime import datetime

import paths

GOAL_MAX = 4000          # Claude Code refuses a longer /goal condition (6267 was refused in 4 s, PLN1174)
ROUNDS = 'integrator'    # under the instance cache
RUNNERS = ('goal', 'agent')
BIN_ENV = 'AGENT_CLAUDE_BIN'
WAIT_EVERY_S = 30
WAIT_MAX_MIN = 20
# The launcher writes the pid before the start, so a round it wrote always has both. A start with no pid comes from an
# older round or one written by hand: it counts as running for this long after the start, then as ended.
START_GRACE_S = 60
# During an execve (nohup becoming bash) /proc/<pid>/cmdline of a live process reads empty for a moment: alive() reads it
# again, this many times and this far apart, before it answers.
CMDLINE_TRIES = 50
CMDLINE_EVERY_S = 0.02
NEW_ROUND_TRIES = 5        # new_round: tries when the rounds folder vanishes under it (a refused prepare)
LAUNCH_LOCK = '.launch.lock'   # in the rounds folder: checking for a running round and starting one are one step
MCP_ENV = {'ENABLE_CLAUDEAI_MCP_SERVERS': 'false'}   # the documented switch for the claude.ai connectors

# the limits an Agent(worker) gets from its own definition (shared/agents/worker.md); a headless run has no such file
LIMITS = ('LIMITES (os mesmos do worker do time): nunca mandar mensagem a pessoas (Slack, Teams, Google Chat, e-mail): '
          'recado vira rascunho no volta.md; nunca gravar estado do agent (pendencias, KPIs, licoes, daily, tarefas do '
          'Planou ou do Notion): vai como ESTADO SUGERIDO no volta.md; sem atribuicao em commit, PR ou codigo.')

# The headless run has no agent_type, so the guard hook's worker rules (no message to people) do not reach it. It needs
# no MCP server: --strict-mcp-config with no --mcp-config loads none of the configured ones and MCP_ENV turns off the
# claude.ai connectors Claude Code fetches itself. --no-chrome: the CLI merges the browser extension's MCP config into
# the dynamic one and --strict-mcp-config keeps it, so with the extension on by default the run would drive the
# person's real browser, signed in. These are denied on top: the connectors that reach people or their
# records and the Bash calls the guard counts as a message (a partial barrier: a pattern never covers every spelling of
# a command; the real one is the MCP cut). One argv element: --disallowedTools takes a list. The connector names follow
# the account's connectors, so this list is never complete (the barrier is --strict-mcp-config plus MCP_ENV
# and --no-chrome); the
# read-only ones (Booking_com, Expedia) stay off it.
DENY_TOOLS = ('mcp__claude_ai_Slack', 'mcp__claude_ai_Gmail', 'mcp__claude_ai_Google_Chat',
              'mcp__claude_ai_Microsoft_Teams', 'mcp__claude_ai_Outlook',
              'mcp__claude_ai_Google_Calendar', 'mcp__claude_ai_Docusign', 'mcp__claude_ai_Google_Drive',
              'mcp__claude_ai_Notion', 'mcp__claude_ai_Dropbox', 'mcp__claude_ai_Claude_Docs',
              'mcp__claude_ai_Figma', 'mcp__claude_ai_Postman',
              'Bash(*slack.com/api/chat.*)', 'Bash(*hooks.slack.com*)', 'Bash(*chat.googleapis.com*)',
              'Bash(*graph.microsoft.com*sendMail*)', 'Bash(*graph.microsoft.com*/chats*)',
              'Bash(*teams_pull.py*send*)', 'Bash(*teams_pull.py*reply*)',
              'Bash(*slack_pull.py*send*)', 'Bash(*slack_pull.py*reply*)')

# $1 round folder, $2 repo, then the command. The launcher writes this shell's pid (Popen's: nohup execs bash), and the
# caller waits on it, never on a name match
SCRIPT = ('D="$1"; R="$2"; shift 2; '
          'if cd "$R"; then "$@" < "$D/prompt.txt" > "$D/out.json" 2> "$D/err.log"; echo "EXIT=$?" >> "$D/err.log"; '
          'else echo "EXIT=9 (sem a pasta do repositorio)" >> "$D/err.log"; fi; date +%s > "$D/end"')


def options(cfg):
    bc = cfg.get('behavior_config') if isinstance(cfg.get('behavior_config'), dict) else {}
    rel = bc.get('batch-release')
    return rel if isinstance(rel, dict) else {}


def runner(cfg):
    """'goal' (the default) or 'agent'."""
    v = options(cfg).get('integrator_runner')
    return v if v in RUNNERS else 'goal'


def repo_of(cfg):
    """The repos entry batch-release publishes: by name or path as written, else the same folder spelled another way
    (~ or absolute), else the first one when the option is missing."""
    import dev_brief
    key = options(cfg).get('repo')
    if not key: return dev_brief.pick(cfg)
    e = dev_brief.pick(cfg, key)
    if e is not None: return e
    real = lambda x: os.path.realpath(os.path.expanduser(x))
    return next((r for r in cfg.get('repos') or [] if isinstance(r, dict) and isinstance(r.get('path'), str)
                 and real(r['path']) == real(key)), None)


def queue(cfg):
    """(branches in integration, since) from the release queue, read only (release_due owns the file)."""
    h = next((h for h in cfg.get('hooks') or [] if isinstance(h, dict) and h.get('type') == 'release_due'), {})
    rf = h.get('ready_file') if isinstance(h.get('ready_file'), str) else 'data/release_queue.json'
    try:
        with open(paths.expand(rf), encoding='utf-8') as f: q = json.load(f)
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError) as e:
        raise SystemExit(f'fila de release ilegivel: {e}')
    if not isinstance(q, dict): return [], None
    names = [b for b in q.get('integrating') or [] if isinstance(b, str)]
    return names, q.get('integrating_since') if names else None


def condition(d, repo, branches, version=None, deploy_log=None, check=None, after=None):
    """The /goal condition (without the `/goal ` prefix): short and checkable by command; the request is in brief.md."""
    base = repo.get('base') or 'main'
    tag = f'tag anotada {version}' if version else 'tag anotada da versao nova (a regra de versao do pedido)'
    items = [f'cada branch do lote ({", ".join(branches)}) esta na {base} por fast-forward, ou foi devolvida com o motivo '
             'escrito no volta.md',
             f'{tag} na ponta da {base}, enviada ao remoto (git ls-remote --tags confere)',
             check or 'o deploy do pedido saiu com codigo 0 e a checagem de saude dele mostrou a versao e o commit da tag no ar']
    if deploy_log:
        log = shlex.quote(os.path.expanduser(deploy_log))    # a command the model runs: the ~ expanded, then quoted
        items.append(f'tail -n1 {log} | cat -A mostra a linha deste deploy com ^I entre os campos')
    items.append(after or 'cada passo que o pedido manda rodar depois do deploy rodou ate o fim (qualquer saida, relatada '
                          'no volta.md)')
    items.append(f'{d}/volta.md existe com o relatorio no formato VOLTA do pedido')
    listed = '; '.join(f'({i}) {t}' for i, t in enumerate(items, 1))
    return (f'Leia e cumpra o pedido inteiro em {d}/brief.md antes de qualquer outra coisa. Voce e o INTEGRADOR do release '
            f'em lote de {_name(repo)}. Esta meta so esta cumprida quando TODOS estes itens forem verdade, conferidos por '
            f'comando: {listed}. Se o release nao puder sair (todas as branches devolvidas, deploy que voltou sozinho '
            'para a versao anterior, decisao da pessoa pendente), a meta se cumpre com o volta.md dizendo o que segurou '
            'e qual versao ficou no ar, sem decidir pela pessoa. Enquanto houver trabalho em background, espere e '
            'confira; nunca encerre com a meta pela metade.')


def _name(repo):
    import schema
    return schema.repo_name(repo)


def add_dirs(cfg, repo, d):
    """The folders the run works in besides the repo (its cwd): the round, the worktrees and the folders of the locks
    and of the deploy log and e2e marker; only the ones that exist, once each."""
    rel = options(cfg)
    path = repo['path']
    cand = [d, repo.get('worktrees') or os.path.join(os.path.dirname(os.path.normpath(path)) or '.', 'wt')]
    for k in ('test_lock', 'deploy_lock', 'deploy_log', 'e2e_marker'):
        v = rel.get(k)
        if isinstance(v, str) and v.strip(): cand.append(os.path.dirname(os.path.expanduser(v)))
    out = []
    for x in cand:
        x = os.path.normpath(os.path.expanduser(x)) if x else None
        if x and os.path.isdir(x) and x not in out: out.append(x)
    return out


def rounds_dir():
    return os.path.join(paths.CACHE_DIR, ROUNDS)


def new_round(now=None):
    """Creates and returns a new round folder; two prepares in the same minute each get their own (-2, -3...)."""
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M')
    base = os.path.join(rounds_dir(), stamp)
    d, n, gone = base, 2, 0
    while True:
        try:
            os.makedirs(d)
            return d
        except FileExistsError:
            d, n = f'{base}-{n}', n + 1
        except FileNotFoundError:
            # a refused prepare removed the empty rounds folder between makedirs creating it and the round's mkdir;
            # bounded, because a parent that never stays (a dangling symlink) would loop forever
            gone += 1
            if gone >= NEW_ROUND_TRIES: raise


def _refuse_if_busy():
    busy = running_round()
    if busy: raise SystemExit(f'integrador ainda roda em {busy}: report ou wait, nunca um segundo para o mesmo lote')


def prepare(cfg, request, version=None, check=None, after=None, now=None):
    """(folder, condition) of a new round; SystemExit(message) when it cannot go."""
    if runner(cfg) != 'goal':
        raise SystemExit('integrator_runner e "agent": dispare o integrador pelo Agent(worker), como antes')
    repo = repo_of(cfg)
    if repo is None: raise SystemExit('sem repositorio de release (behavior_config.batch-release.repo ou "repos")')
    branches, _ = queue(cfg)
    if not branches: raise SystemExit('sem integracao aberta: --release-queue start antes')
    if not (request or '').strip(): raise SystemExit('pedido vazio: o pedido inteiro do integrador pelo stdin ou --brief')
    _refuse_if_busy()
    if version and not re.fullmatch(r'v?\d+\.\d+\.\d+', version): raise SystemExit(f'--version: {version!r} (vX.Y.Z)')
    d = new_round(now)
    try:
        goal = condition(d, repo, branches, version, options(cfg).get('deploy_log'), check, after)
        if len(goal) > GOAL_MAX:
            listed = len(', '.join(branches))
            fix = (f'a lista de branches do lote tem {listed}: integre um lote menor (--release-queue abort e start de '
                   'novo com menos branches prontas)' if listed > max(len(check or ''), len(after or ''))
                   else 'encurte --check/--after; o resto vai no pedido')
            raise SystemExit(f'condicao com {len(goal)} caracteres (maximo {GOAL_MAX}): {fix}')
    except BaseException:
        for x in (d, rounds_dir()):       # still empty: a refused round leaves no folder (rounds_dir only when empty)
            try: os.rmdir(x)
            except OSError: pass
        raise
    with open(os.path.join(d, 'brief.md'), 'w', encoding='utf-8') as f:
        f.write(request.rstrip() + f'\n\n{LIMITS}\n\nVOLTA EM ARQUIVO: antes de encerrar, escreva o relatorio final (o formato VOLTA '
                                   f'deste pedido) em {d}/volta.md; a sessao le so esse arquivo e o JSON da rodada.\n')
    with open(os.path.join(d, 'prompt.txt'), 'w', encoding='utf-8') as f:
        f.write(f'/goal {goal}\n')
    return d, goal


def command(cfg, d, binary):
    repo = repo_of(cfg)
    dirs = [x for p in add_dirs(cfg, repo, d) for x in ('--add-dir', p)]
    return [binary, '-p', '--permission-mode', 'bypassPermissions', '--output-format', 'json', '--strict-mcp-config',
            '--no-chrome', '--disallowedTools', ','.join(DENY_TOOLS), *dirs]


def find_bin(arg=None):
    b = arg or os.environ.get(BIN_ENV) or shutil.which('claude')
    if not b: raise SystemExit(f'CLI nao encontrado: --bin ou ${BIN_ENV}')
    b = os.path.expanduser(b)
    if not (os.path.isfile(b) and os.access(b, os.X_OK)): raise SystemExit(f'--bin: {b} nao e executavel')
    return b


def _check_round(d):
    d = os.path.abspath(os.path.expanduser(d))
    if not os.path.isfile(os.path.join(d, 'prompt.txt')): raise SystemExit(f'{d}: nao e uma rodada (sem prompt.txt)')
    return d


def launch(cfg, d, binary=None):
    """Starts the run detached; returns its pid. Refuses a round already started and any round still running. The
    check and the start hold the rounds folder's lock, so two launchers at once never both start one."""
    d = _check_round(d)
    repo = repo_of(cfg)
    cmd = command(cfg, d, find_bin(binary))
    os.makedirs(rounds_dir(), exist_ok=True)
    with open(os.path.join(rounds_dir(), LAUNCH_LOCK), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)              # released when the file closes; close_fds keeps it from the run
        if any(os.path.exists(os.path.join(d, f)) for f in ('start', 'pid')):
            raise SystemExit(f'{d}: rodada ja disparada (report)')
        _refuse_if_busy()                 # checked again at launch time, not only when the round was prepared
        try:
            p = subprocess.Popen(['nohup', 'bash', '-c', SCRIPT, '_', d, os.path.expanduser(repo['path']), *cmd],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True, close_fds=True, env={**os.environ, **MCP_ENV})
        except OSError as e:
            raise SystemExit(f'nao disparou: {e}')
        with open(os.path.join(d, 'pid'), 'w') as f: f.write(f'{p.pid}\n')    # pid first: a start alone never got one
        with open(os.path.join(d, 'start'), 'w') as f: f.write(f'{int(time.time())}\n')
    return p.pid


def _read(d, name):
    try:
        with open(os.path.join(d, name), encoding='utf-8', errors='replace') as f: return f.read()
    except OSError:
        return None


def _int(s):
    try: return int((s or '').strip())
    except ValueError: return None


def _pid(d):
    return _int(_read(d, 'pid'))


def _proc(n):
    """(state, process group) of /proc/<n>, None when it is gone."""
    try:
        with open(f'/proc/{n}/stat', 'rb') as f: fields = f.read().rsplit(b')', 1)[1].split()
        return fields[0].decode(), int(fields[2])
    except (OSError, IndexError, ValueError):
        return None


def _argv(n):
    """The argv elements of /proc/<n>/cmdline, [] when it is empty (a zombie, or a process in the middle of an execve).
    Raises OSError."""
    with open(f'/proc/{n}/cmdline', 'rb') as f: return [a for a in f.read().split(b'\0') if a]


def _mine(n):
    try: return os.stat(f'/proc/{n}').st_uid == os.getuid()
    except OSError: return False


def _real(x):
    return os.path.realpath(os.fsdecode(x))


def alive(pid, d):
    """Whether the round in `d`, started as the group leader `pid`, still runs.
    The leader alive: it must be this round's shell, with the round folder as one of its argv elements (a reused pid
    has another command line), both sides compared by realpath. An empty command line is not an answer yet (an execve
    under way): it is read again for about a second at most, and still empty is not this round. The leader gone or a
    zombie: the CLI may outlive its shell, so any live process of this user still in the group counts (the kernel does
    not hand out a pid that is still a process group id). The members are not matched by argv: the CLI renames its
    process title. A group of another user (os.killpg says PermissionError) is checked by /proc the same way. A
    pid of 1 or less or too big for a pid (a corrupted pid file) is never a round. Without a readable /proc, os.killpg
    on the group answers alone (EPERM: not ours)."""
    if not isinstance(pid, int) or pid <= 1: return False
    denied = False
    try: os.killpg(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: denied = True
    except (OSError, OverflowError): return False   # EINVAL, or a number past what pid_t holds
    if not os.path.isdir('/proc/self'): return not denied   # EPERM: no member is ours, so not this round
    for left in reversed(range(CMDLINE_TRIES)):
        leader = _proc(pid)               # read again too: a leader that died meanwhile is for the group check below
        if not leader or leader[0] == 'Z': break
        if leader[1] != pid: return False
        try: argv = _argv(pid)
        except OSError: return not denied
        if argv:
            want = _real(d)
            return any(a.startswith(b'/') and _real(a) == want for a in argv)
        if not left: return False
        time.sleep(CMDLINE_EVERY_S)
    try: procs = os.listdir('/proc')
    except OSError: return not denied
    for n in procs:
        p = _proc(n) if n.isdigit() else None
        if p and p[1] == pid and p[0] != 'Z' and _mine(n): return True
    return False


def state(d):
    """'running', 'ended' (end written, the round's processes gone, or a start that never got a pid) or 'new'."""
    if os.path.exists(os.path.join(d, 'end')): return 'ended'
    start = _int(_read(d, 'start'))
    pid = _pid(d)
    if pid is None:
        if start is None: return 'new'
        return 'running' if time.time() - start < START_GRACE_S else 'ended'
    return 'running' if alive(pid, d) else 'ended'


def wait(d, max_min=WAIT_MAX_MIN, every=WAIT_EVERY_S):
    """0 ended, 3 still running after max_min, 2 never launched."""
    limit = time.time() + max_min * 60
    while True:
        st = state(d)
        if st == 'new': return 2
        if st == 'ended': return 0
        if time.time() >= limit: return 3
        time.sleep(every)


def transcript_of(session_id):
    if not session_id or not re.fullmatch(r'[A-Za-z0-9_-]{6,80}', session_id): return None
    from watch_core import config
    hits = sorted(glob.glob(os.path.join(glob.escape(config.claude_dir()), 'projects', '*', f'{session_id}.jsonl')),
                  key=os.path.getmtime, reverse=True)
    return hits[0] if hits else None


def measure(path):
    """(context tokens of the last answer, tool calls) of a transcript."""
    from watch_core import phases
    last, tools = None, set()
    for e in phases.read(path):
        if e.get('type') != 'assistant': continue
        m = e.get('message') or {}
        u = m.get('usage')
        if isinstance(u, dict):
            last = sum(int(u.get(k) or 0) for k in ('input_tokens', 'cache_creation_input_tokens',
                                                     'cache_read_input_tokens', 'output_tokens'))
        for b in m.get('content') or []:
            if isinstance(b, dict) and b.get('type') == 'tool_use': tools.add(b.get('id') or id(b))
    return last, len(tools)


def report(d):
    """(lines, exit code): 0 ended, 3 still running, 2 never launched."""
    st = state(d)
    start = _int(_read(d, 'start'))
    head = f'rodada: {d}'
    if st == 'new': return [head, 'preparada e nunca disparada (prepare --launch para uma nova)'], 2
    if st == 'running':
        since = datetime.fromtimestamp(start).strftime('%H:%M') if start else '?'
        return [head, f'integrador ainda roda (pid {_pid(d)}, desde {since}): wait {d}'], 3
    end = _int(_read(d, 'end'))
    err = _read(d, 'err.log') or ''
    codes = re.findall(r'^EXIT=(\d+)', err, re.M)
    code = int(codes[-1]) if codes else None
    try: out = json.loads(_read(d, 'out.json') or '')
    except ValueError: out = None
    out = out if isinstance(out, dict) else {}
    volta = os.path.join(d, 'volta.md')
    has_volta = os.path.isfile(volta) and os.path.getsize(volta) > 0
    dur = (end - start) if start and end else None
    lines = [head, f'integrador (goal) terminou' + (f' as {datetime.fromtimestamp(end).strftime("%H:%M")}' if end else ' sem end')
             + (f', {dur // 60} min' if dur is not None else '') + f', EXIT={code if code is not None else "?"}']
    warn = []
    if not end: warn.append('o processo sumiu sem escrever o end (morto?)')
    if code not in (0, None): warn.append(f'saiu com codigo {code} (err.log)')
    if out.get('is_error') or (out.get('subtype') and out.get('subtype') != 'success'):
        warn.append(f'resultado com erro ({out.get("subtype") or "is_error"})')
    if not has_volta: warn.append('sem volta.md: nao fechar a fila de release por esta volta; conferir main, tag e log de deploys')
    lines.append(f'volta: {volta}' if has_volta else 'volta: (nao escrita)')
    for w in warn: lines.append(f'ATENCAO: {w}')
    path = transcript_of(out.get('session_id'))
    nums = []
    if path:
        tokens, steps = measure(path)
        if tokens is not None: nums.append(f'--tokens {tokens}')
        nums.append(f'--steps {steps}')
    if dur is not None: nums.append(f'--duration-ms {dur * 1000}')
    if path: nums.append(f'--phases-from {path}')
    lines.append('entrega: ' + (' '.join(nums) if nums else '(sem numeros: transcript nao achado)')
                 + ('' if path else f' (session_id {out.get("session_id") or "ausente"} no out.json)'))
    lines.append('resultado sugerido: ' + ('ler o volta.md (feito ou parcial)' if not warn else 'parcial ou falhou, pelo volta.md e pelo log de deploys'))
    return lines, 0


def _rounds():
    return [os.path.dirname(p) for p in sorted(glob.glob(os.path.join(glob.escape(rounds_dir()), '*', 'prompt.txt')))]


def running_round():
    return next((d for d in reversed(_rounds()) if state(d) == 'running'), None)


def _round_arg(d):
    """The round given, else the one still running, else the last launched (a round only prepared never hides it), else
    the last one; None when there is none."""
    if d: return _check_round(d)
    ds = _rounds()
    if not ds: return None
    return running_round() or next((x for x in reversed(ds) if state(x) != 'new'), ds[-1])


def cli(cfg, rest):
    ap = argparse.ArgumentParser(prog=f'agent.py {paths.NAME} --integrator')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--launch', action='store_true'); p.add_argument('--bin')
    p.add_argument('--version'); p.add_argument('--check'); p.add_argument('--after'); p.add_argument('--brief')
    p = sub.add_parser('wait'); p.add_argument('dir', nargs='?')
    p.add_argument('--max-min', type=float, default=WAIT_MAX_MIN)
    p = sub.add_parser('report'); p.add_argument('dir', nargs='?')
    a = ap.parse_args(rest)
    try:
        if a.cmd == 'prepare':
            if a.brief:
                with open(os.path.expanduser(a.brief), encoding='utf-8') as f: request = f.read()
            else:
                request = '' if sys.stdin.isatty() else sys.stdin.read()
            binary = find_bin(a.bin) if a.launch else None     # before the round: a missing CLI leaves nothing
            d, goal = prepare(cfg, request, a.version, a.check, a.after)
            print(f'rodada: {d}')
            print(f'condicao: {len(goal)} de {GOAL_MAX} caracteres')
            if not a.launch:
                print('so preparada: para disparar, prepare --launch de novo (esta fica sem uso)')
                return 0
            pid = launch(cfg, d, binary)
            print(f'integrador disparado (pid {pid})')
            print(f'esperar em background: agent.py {paths.NAME} --integrator wait {d} (exit 3: ainda roda, repetir)')
            return 0
        d = _round_arg(a.dir)
        if d is None:
            print('nenhuma rodada do integrador (goal)')
            return 0
        if a.cmd == 'wait':
            code = wait(d, a.max_min)
            if code == 3:
                print(f'rodada: {d}\nainda roda depois de {a.max_min:g} min: wait de novo')
                return 3
        lines, code = report(d)
        print('\n'.join(lines))
        return code
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f'--integrator {a.cmd}: {e.code}', file=sys.stderr)
            return 2
        raise

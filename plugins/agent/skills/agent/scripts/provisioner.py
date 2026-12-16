#!/usr/bin/env python3
"""Local provisioner: creates the agent instances a person asked for on Planou's Time screen (PLN0111).

A user service (systemd, see ../provisioner/) that follows Planou through /v1/provisioner (Planou's side is PLN0110)
and, for each agent the person asked for:

  1. reports `creating`, makes ~/.config/agent/<name>/ from the template (config-example/dev: config.json and
     instructions.md, with the roles as behaviors) and a marker data/provisioned.json with the agent id; in the
     workspace (paths.workspace_for: config "workspace", else ~/WorkWatch/{instance} for every instance, PLN0982),
     config/, memory/ and handoff.md are made with links at their places of origin (PLN0410, prepare_workspace and
     link_workspace); CONTEXT.md comes with the first --load;
  2. runs `agent.py <name> --validate` (before the key leaves the vault, so a broken config never burns it);
  3. picks up the key once and writes it to secrets/planou.env (0600, folder 0700); reports `validated`;
     PLN1253: right after, the vault key of the instance (vault_key): the X25519 pair made here in secrets/cofre.key
     (0600, never replaced: a new public key drops the employee's envelopes on Planou) and its public key registered with
     POST /v1/vault/key under the agent's own key (scope vault:key, which only the key handed here carries); the
     fingerprint goes to the log, the same the employee's page shows. Once per agent key (data/provisioned.json "vault":
     a hash of which key, never the key); a 403 (a key without the scope) waits for a new key, a network failure or a
     missing libsodium is tried again after retry_s; an instance made before the vault gets it on its next pass. It
     never fails the creation. ~/.local/bin/cofre is linked to scripts/cofre.py when the name is free. Before it, a
     computer without libsodium gets the PyNaCl pinned by hash in a private folder per Python (vault.ensure_pynacl:
     pip --target, never --user), for this provisioner's Python and for the python3 of the PATH that runs `cofre`;
     without pip, the reason goes to Planou in the detail of terminal_open/runner_up ("cofre: ...", vault_note) until
     it is fixed;
  4. runs `config-snapshot` (when it exists; a failure does not stop the flow);
  5. adds the instance to ~/.config/team/agents.json (the Team Terminals extension opens `team <name>`) and reports
     `terminal_open`; later, `runner_up` once cache/runner/runner.pid names a live runner of the instance. No runner
     `session_timeout_s` (120) after a live `terminal_open` it reported: `terminal_open` again, with NO_SESSION as the
     detail (PLN0217: the extension lost the agents.json change and nothing opened the terminal).
     PLN0297: the session lives in a terminal window, `planou-agent <name>` (employee.sh: Planou's join command
     ends there), which holds the launcher's lock and opens the session again when it ends. Pausing, removing or
     archiving an employee whose window is open writes ~/.config/team/<name>.restart ("pausado ...", "removido ...",
     "saiu ..."): the window closes the session and leaves. No session `session_timeout_s` after `terminal_open`:
     NO_SESSION gives the command that opens the window.
     Optional, off by default since PLN0297 (`session_fallback`: "tmux", PLN0296): no runner `session_fallback_s` (60)
     after that `terminal_open` and nobody holding the launcher's lock, the provisioner starts the session itself,
     `team <name>` in a detached tmux (socket agent-<name>, in a scope of its own under systemd so a restart of this
     service never kills it) and reports `terminal_open` with FALLBACK_UP. Pausing, removing or archiving closes that
     tmux session. After a reboot of the machine (another boot id), an employee whose tmux this provisioner opened and
     whose runner, lock and tmux are gone gets `terminal_open` again, once per boot, and the same steps run.

Update without git (PLN0297, "auto_update", on unless false in config.json): when the plugin copy in use is the
installer's archive copy (`.planou-install` at its root, no .git), every `update_every_s` (1800) the provisioner reads
the latest release of davibauer/planou-agent (the tag from the redirect of releases/latest, no GitHub API), and for a
newer version downloads planou-agent-vX.Y.Z.tar.gz, checks it against the .sha256 of the same release, unpacks it next
to the copy and swaps the folder, like install.sh. The service then restarts on it (75) and the windows open new
sessions on it when idle.
PLN0352: the installer's copy may also be a git clone of davibauer/planou-agent (made before the archive installer).
With the same switch, interval and release read, that clone moves to the release tag by `git fetch --tags origin` and
`git merge --ff-only <tag>` (never the tip of main, never a rewrite), only when it is the installer's folder
(PLANOU_INSTALL_DIR, default ~/.local/share/planou/claude-plugins), its origin is davibauer/planou-agent, it is on main
and it has no change in a tracked file, no commit origin does not have and no untracked file where origin's main has
one (other untracked files do not count; the rule is watch_core/self_update.py, PLN0353, which the runner's heartbeat
also reports to Planou as plugin_self_update). Any other
git copy (a clone of development such as ~/src/claude-plugins) is never touched: one log line per reason, kept in
data/update.json until the reason changes. After the swap, the same as the archive: restart on it (75), the canary.
PLN0452: held back (a git_skip reason, or a refused swap or fast-forward) for more than a day with a newer release out,
one Planou alert (medium) with the reason, the files, the version in use and the one out, at most once a day while it
lasts, and a low "voltou" when it moves again; through watch_core.planou.raise_alert under a local agent's key.

Adopted agents (PLN0188): every pass also sends Planou the inventory of the machine (the agents of
~/.config/team/agents.json and the agent plugin's instances missing from it, through team_agents) with the state of
each runner: up, stopped (turned off) or crashed (turned on, runner not up on two passes in a row). A name that matches
an employee links the two; for those the provisioner follows "desired" without ever creating, changing the config of
or removing the instance: `paused` stops the runner (runner.sh of the agent plugin, or <skill>/scripts/runner.sh of an
agent with a plugin of its own, resolved by team_agents.resolve) and turns the entry off in agents.json (the Team
Terminals extension closes the terminal); `run` turns it on again (the extension opens `team <name>`).

It also follows "desired": `paused` stops the runner, turns the entry off in agents.json and reports `paused`; `run`
after that turns it on again (`terminal_open`); `remove` stops the runner, takes the entry out of agents.json, deletes
the secrets, moves the instance folder to ~/.config/agent-provisioner/removed/ and reports `removed`. It removes only an
instance it created (the marker with the same agent id). A new key put in the vault (the person clicked "Gerar chave
nova") is picked up and written over the old one, and a failed agent is tried again with it.

An employee that left this computer (PLN0205: moved to another computer, or taken off when the computer was revoked;
Planou's PLN0203) is no longer in the list, and its old key is revoked. Only on a valid answer of the list (never on a
network error, a Planou down, a 401 or an answer out of shape) each instance with this provisioner's marker whose agent
id the list no longer has is archived: the runner stopped, the entry taken out of agents.json (team_agents.remove), the
secrets deleted and the folder (with the team .session) moved to ~/.config/agent-provisioner/departed/, data kept.
Nothing goes to Planou about it (the employee is another computer's now). An instance without the marker (an adopted
one, or one made by hand) is never archived.

An adopted employee moved to another computer (PLN1215; Planou's PLN1213 answers its heartbeat and poll from this host
with "moved") gets only its runner stopped, with the runner.stopped mark (stop_adopted), once per move, and only when
its own heartbeat or poll said so (data/planou-moved.json of the instance, written by watch_core.planou). Never by its absence
from the inventory answer (an answer out of shape, a re-paired computer or a recreated employee would stop agents that
did not move). A data/planou-moved.json whose host is not this machine came in an export package: ignored and removed. Its
session, config and agents.json entry are left alone.

The hosted move from this computer (PLN1386, move_origin.py): every pass reads GET /v1/provisioner/moves; a move the
person confirmed on the employee's page waits for the handoff (data/handoff.md, up to 5 min), then `agent.py <inst>
--export --to-key <public key> --upload <move>` runs detached (export_upload.py: stops the runner, packs, encrypts for
the destination's key, sends in parts, completes), one move at a time and taken up again after a restart. A move that
ends without going (cancelled, failed, expired) turns the runner back on (runner.stopped out, the window restarts the
session); while the package is on Planou the runner stays stopped.

A session that stopped (PLN1367): the runner wakes the session by ending and the session relaunches it; when Claude Code
falls right then, nobody does and the agent stays silent. The runner leaves cache/runner/woke.at on the way out and its
next start removes it. Every pass, an agent plugin instance turned on whose runner is down with a woke.at older than
stale_wake_s (3600) gets, in its business hours (business_hours Mon to Fri, tz_hours), one high alert under its own key,
"sessão de <name> parada desde HH:MM: abra de novo com planou-agent <name>", withdrawn when the runner is back or the
agent is then stopped on purpose, turned off or left by the memory guard (Provisioner.stale_wake). Turned on again, the
same hour counts from that moment before any alert; one answered with Ciente is not raised again for that wake.

Secrets: the key is never printed, logged, passed as a process argument or put in an environment variable; it goes
from the HTTP answer straight to the 0600 file. The provisioner's own credential (PLANOU_PROVISIONER_KEY=pl_pv_...) is
read from ~/.config/agent-provisioner/secrets/planou.env, which must be 0600, and stays in memory. It comes from
`provisioner.py pair <code>` (PLN0196: the code of Time > Computadores, one credential per computer, which
Planou accepts from anywhere since PLN0191, e.g. https://app.planou.com/v1) or from Planou's
scripts/connect-provisioner.sh (the server's own, accepted only on that machine: http://127.0.0.1:5068/v1). The base URL
is https, or http on loopback only; HTTP proxies are ignored (Planou refuses the script credential through a proxy).

  ~/.config/agent-provisioner/
    config.json        optional: base_url, interval_s, template, agents_file, snapshot_cmd, runner, retry_s,
                       session_timeout_s, session_fallback ("off" or "tmux"), session_fallback_s, auto_update,
                       update_every_s, releases_url, stale_wake_s, stale_busy_s (PLN1367)
    data/update.json   when the release was last read, the last update and why the git clone was skipped (auto_update)
    secrets/planou.env PLANOU_PROVISIONER_KEY=pl_pv_...   (0600)
    data/state.json    retry and terminal_open bookkeeping per agent id (never a key)
    removed/           instances taken out by a removal, without their secrets
    departed/          instances of employees that left this computer (PLN0205), without their secrets
    provisioner.lock   one provisioner at a time

Usage:
  provisioner.py run [--interval S]   loop (the service)
  provisioner.py once                 one pass and leave
  provisioner.py status               what Planou asks and what exists on this machine (no key)
  provisioner.py check                credential file, base URL and one call to Planou
  provisioner.py pair [<code>] [--base-url URL]
                                      without <code>, read from a hidden prompt (terminal) or stdin (PLN0192);
                                      connect this computer: trades the code of Time > Computadores for the
                                      credential (written 0600, never shown) and sets base_url in config.json;
                                      Planou on in the watch-core config when missing ("planou.enabled", and
                                      "planou.base_url" unless the address is loopback), also when an employee is
                                      created here (planou_on_lines, PLN1417)
"""
import fcntl, hashlib, json, os, platform, re, shlex, socket, shutil, signal, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(SCRIPTS)
BEHAVIORS_DIR = os.path.join(SKILL_DIR, 'behaviors')
PLUGIN_DIR = os.path.dirname(os.path.dirname(SKILL_DIR))


def _user_agent():
    """`planou-agent-provisioner/<plugin version>`, read once. Every urllib Request carries it: the Cloudflare in front of
    app.planou.com answers 403 "error code: 1010" to urllib's default (Python-urllib/3.x)."""
    try:
        with open(os.path.join(PLUGIN_DIR, '.claude-plugin', 'plugin.json'), encoding='utf-8') as f:
            v = str(json.load(f).get('version') or '').strip()
        if re.fullmatch(r'[0-9A-Za-z.+-]{1,40}', v): return 'planou-agent-provisioner/' + v
    except (OSError, ValueError, AttributeError):
        pass
    return 'planou-agent-provisioner'


USER_AGENT = _user_agent()

NAME_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,60}')          # the agents.json rule (no "_"), also blocks path tricks
SECRET_RE = re.compile(r'pl_[a-z]{2}_[A-Za-z0-9_\-]+')
LOOPBACK = ('127.0.0.1', 'localhost', '::1')
STATUSES = ('creating', 'validated', 'terminal_open', 'runner_up', 'paused', 'removed', 'error')
PUBLIC_BASE_URL = 'https://app.planou.com/v1'
DEFAULTS = {'base_url': 'http://127.0.0.1:5068/v1', 'interval_s': 30, 'retry_s': 600, 'template': None,
            'agents_file': '~/.config/team/agents.json', 'snapshot_cmd': 'config-snapshot', 'runner': None,
            'timeout_s': 15, 'session_timeout_s': 120, 'session_fallback': 'off', 'session_fallback_s': 60,
            'auto_update': True, 'update_every_s': 1800, 'releases_url': 'https://github.com/davibauer/planou-agent/releases',
            'stale_wake_s': 3600, 'stale_busy_s': 600}
BASE_BEHAVIOR = 'task-queue'
DEV_BEHAVIOR = 'delegate-to-worker'
DEFAULT_ROLES = [DEV_BEHAVIOR]
MARKER = 'provisioned.json'


class Fail(Exception):
    """A step failed: the message (pt-BR, one line, never a secret) goes to Planou as the `error` detail."""


class ApiError(Exception):
    def __init__(self, status, code):
        super().__init__(f'HTTP {status} {code}')
        self.status, self.code = status, code


# ---------------------------------------------------------------- paths and small helpers

def home(*p): return os.path.join(os.path.expanduser('~'), *p)
def prov_dir(*p): return home('.config', 'agent-provisioner', *p)
def agent_base(): return home('.config', 'agent')
def team_dir(): return home('.config', 'team')


def redact(text):
    return SECRET_RE.sub('pl_**_***', str(text))


def log(msg):
    print(f'{datetime.now().isoformat(timespec="seconds")} {redact(msg)}', flush=True)


def one_line(text, limit=300):
    t = ' '.join(redact(text).split())
    t = ''.join(ch for ch in t if ch.isprintable())
    return t if len(t) <= limit else t[:limit - 3] + '...'


def write_atomic(path, text, mode=0o600):
    """Temp file in the same folder, fsync, rename: a reader never sees half a file."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.', dir=d)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'w') as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def since(mark):
    """Seconds since `mark`, a time.time() an earlier pass saved in state.json. Never negative: the wall clock can step
    back between two passes (NTP, or WSL2 resyncing with the host, seen at about 10 s every 30 s), and a mark "in the
    future" would hold a wait of 0 s, or any wait, for as long as the clock is behind. monotonic() does not survive the
    process (state.json is read by the next pass), so the clamp is the fix."""
    return max(0.0, time.time() - (mark or 0))


def read_json(path, default):
    try:
        with open(path) as f: return json.load(f)
    except (OSError, ValueError):
        return default


def load_settings():
    cfg = dict(DEFAULTS)
    f = prov_dir('config.json')
    if os.path.exists(f):
        try:
            with open(f) as fh: data = json.load(fh)
        except (OSError, ValueError) as e:
            raise SystemExit(f'provisionador: {f} ilegivel ({e.__class__.__name__})')
        if not isinstance(data, dict): raise SystemExit(f'provisionador: {f} precisa ser um objeto JSON')
        cfg.update({k: v for k, v in data.items() if k in DEFAULTS and v is not None})
    problem = base_url_problem(str(cfg['base_url']))
    if problem: raise SystemExit(f'provisionador: base_url {problem}')
    cfg['base_url'] = str(cfg['base_url']).rstrip('/')
    cfg['template'] = os.path.expanduser(cfg['template'] or os.path.join(SKILL_DIR, 'config-example', 'dev'))
    cfg['agents_file'] = os.path.expanduser(cfg['agents_file'])
    cfg['runner'] = os.path.expanduser(cfg['runner'] or os.path.join(SCRIPTS, 'runner.sh'))
    return cfg


def base_url_problem(url):
    """None when fine: https anywhere (a paired computer, PLN0191), or http only on loopback (the credential never
    crosses a network in clear text)."""
    u = urllib.parse.urlparse(url)
    if u.scheme == 'https' and u.hostname: return None
    if u.scheme == 'http' and u.hostname in LOOPBACK: return None
    return ('precisa ser https (ex.: https://app.planou.com/v1) ou http na propria maquina '
            '(127.0.0.1, localhost ou ::1, sem loopback a credencial iria sem criptografia)')


def normalize_base_url(url):
    """'https://app.planou.com' and 'https://app.planou.com/v1/' both become 'https://app.planou.com/v1'."""
    url = url.strip().rstrip('/')
    return url if url.endswith('/v1') else url + '/v1'


def load_credential():
    """PLANOU_PROVISIONER_KEY from the 0600 file. Refuses a file others can read. Never printed."""
    f = prov_dir('secrets', 'planou.env')
    try: st = os.stat(f)
    except OSError:
        raise SystemExit(f'provisionador: sem a credencial em {f} (conecte este computador com '
                         f'"provisioner.py pair <codigo>", o codigo sai em Time > Computadores do Planou)')
    if st.st_mode & 0o077:
        raise SystemExit(f'provisionador: {f} precisa ser 0600 (chmod 600 {shlex.quote(f)})')
    with open(f) as fh:
        for line in fh:
            line = line.strip()
            if line.startswith('PLANOU_PROVISIONER_KEY='):
                v = line.split('=', 1)[1].strip().strip('"\'')
                if v: return v
    raise SystemExit(f'provisionador: {f} sem PLANOU_PROVISIONER_KEY')


# ---------------------------------------------------------------- Planou /v1/provisioner

class Planou:
    def __init__(self, base_url, credential, timeout):
        self.base, self._cred, self.timeout = base_url, credential, timeout
        # no proxy, ever: a proxy adds forwarding headers and Planou refuses them (403 not_local)
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def _call(self, method, path, body=None, raw=None, headers=None):
        """JSON in and out; raw: a binary body (application/octet-stream) instead of JSON, with extra headers."""
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, data=data if data is not None else (b'' if method == 'POST' else None),
                                     method=method)
        req.add_header('Authorization', 'Bearer ' + self._cred)
        req.add_header('Accept', 'application/json')
        req.add_header('User-Agent', USER_AGENT)
        if raw is not None: req.add_header('Content-Type', 'application/octet-stream')
        elif data is not None: req.add_header('Content-Type', 'application/json')
        for k, v in (headers or {}).items(): req.add_header(k, v)
        try:
            with self._open(req, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            code = 'erro'
            try: code = str((json.loads(e.read() or b'{}').get('error') or {}).get('code') or 'erro')
            except (ValueError, AttributeError, OSError): pass
            raise ApiError(e.code, re.sub(r'[^a-z0-9_]', '', code.lower())[:40] or 'erro') from None
        return json.loads(raw or b'{}')

    def agents_body(self):
        return self._call('GET', '/provisioner/agents')

    def agents(self):
        body = self.agents_body()
        return (body.get('agents') if isinstance(body, dict) else None) or []

    def pick_up_key(self, agent_id):
        return self._call('POST', f'/provisioner/agents/{urllib.parse.quote(str(agent_id))}/key')   # no body

    def report(self, agent_id, status, detail=None):
        return self._call('POST', f'/provisioner/agents/{urllib.parse.quote(str(agent_id))}/status',
                          {'status': status, 'detail': detail})

    def inventory(self, items):
        # PLN1216: the hostname of today, the very string the runner sends (heartbeat, ?host=): Planou keeps the last one
        # told, so a renamed computer still matches its employees' "moved". A Planou before PLN1213 ignores it.
        return self._call('POST', '/provisioner/inventory', {'agents': items, 'host': socket.gethostname()})

    # PLN1386: the hosted move, from this (the origin) computer: Planou's PLN1375 (/v1/provisioner/moves)
    def moves(self):
        return self._call('GET', '/provisioner/moves')

    def put_part(self, move_id, n, data, sha):
        return self._call('PUT', f'/provisioner/moves/{urllib.parse.quote(str(move_id))}/parts/{int(n)}', raw=data,
                          headers={'X-Part-Sha256': sha})

    def move_complete(self, move_id, body):
        return self._call('POST', f'/provisioner/moves/{urllib.parse.quote(str(move_id))}/complete', body)

    def move_failed(self, move_id, detail):
        return self._call('POST', f'/provisioner/moves/{urllib.parse.quote(str(move_id))}/failed', {'detail': detail})

    def computer(self, plugin_version):
        """Tells Planou which plugin version runs on this computer (PLN0193: the Time screen shows it)."""
        return self._call('POST', '/provisioner/computer', {'plugin_version': plugin_version})


def tell_version(api, version):
    """Once per start: the plugin version, for the Time screen. True when done or never possible (a Planou without the
    route answers 404: nothing to tell); False to try again on the next pass. Never stops a pass."""
    if not version: return True
    try:
        api.computer(version)
        return True
    except ApiError as e:
        return e.status in (404, 405, 422)
    except (urllib.error.URLError, OSError, ValueError):
        return False


# ---------------------------------------------------------------- agents.json (Team Terminals)

def check_agents_file(path):
    """Fail unless agents.json exists and team_agents reads it: nothing is made for a list that cannot take the agent."""
    import team_agents
    if not os.path.lexists(path):
        raise Fail(f'{path} ainda nao existe; rode `team --list` uma vez (ele cria a lista do time) e o provisionador '
                   'tenta de novo')
    try: team_agents.load()
    except team_agents.AgentsError as e:
        raise Fail(one_line(f'{e}; corrija o arquivo e o provisionador tenta de novo')) from None


def set_agent_entry(path, name, enabled, extra=None):
    """enabled True/False: adds or updates the entry; None: takes it out. Always through team_agents.upsert/remove
    (PLN0112: lock and atomic rename, other agents and fields kept); `extra` (cwd, skill, rotate) goes only into a new
    entry. No file yet: an error asking for `team --list`, which creates it from the launcher's table; seeding it here
    would leave out the agents only that table knows, and the extension would close their terminals."""
    import team_agents
    if os.path.abspath(path) != os.path.abspath(team_agents.agents_file()):
        raise Fail(f'agents_file {path} nao e o do team ({team_agents.agents_file()})')
    check_agents_file(path)
    try:
        cur = agent_entry(path, name, strict=True)
        if enabled is None:
            if cur is None: return False
            team_agents.remove(name)
        elif cur is not None:
            if cur.get('enabled', True) is enabled: return False
            team_agents.upsert({'name': name, 'enabled': enabled})
        else:
            team_agents.upsert({'name': name, 'enabled': enabled, **(extra or {})})
    except team_agents.AgentsError as e:
        raise Fail(one_line(str(e))) from None
    return True


def agent_entry(path, name, strict=False):
    """The agents.json entry of `name`, or None. strict: a broken file raises (team_agents.AgentsError)."""
    import team_agents
    try: entries, _ = team_agents.load()
    except team_agents.AgentsError:
        if strict: raise
        return None
    return next((e for e in entries if e.get('name') == name), None)


# ---------------------------------------------------------------- the instance

def instance_root(name): return os.path.join(agent_base(), name)


def marker(name):
    return read_json(os.path.join(instance_root(name), 'data', MARKER), None)


def ours(name, agent_id):
    m = marker(name)
    return isinstance(m, dict) and m.get('agent_id') == str(agent_id)


def name_in_use(name, agents_file):
    """Why this name cannot be created here, or None. Legacy folders count: agent_root falls back to them."""
    if os.path.lexists(instance_root(name)): return f'a pasta {instance_root(name)} ja existe'
    for legacy in (home('.config', name), home('.config', 'work-watch', name[len('work-watch-'):])
                   if name.startswith('work-watch-') else None):
        if legacy and os.path.isdir(legacy): return f'o nome ja e de um agent antigo ({legacy})'
    if os.path.exists(os.path.join(team_dir(), name + '.session')): return f'o nome ja tem sessao em {team_dir()}'
    if agent_entry(agents_file, name) is not None: return f'o nome ja esta em {agents_file}'
    return None


def slug(text):
    s = re.sub(r'[^a-z0-9-]+', '-', str(text).lower()).strip('-')
    return s or 'projeto'


# The tables of each project autonomy live in project_autonomy (AUTONOMY, RELEASE_CAN). Written once, from the default
# project: after that the current autonomy of the project is read through them (project_autonomy.effective: a config
# still equal to the table of the level written below in "Autonomia no Planou" follows it, an edited one only gets
# stricter), each task carries its own ("autonomy" of `fila ver`)
# and planou_release.limit holds a release back (PLN0566, PLN0744).


def role_defaults(cfg, role):
    """A role that is not a dev role (product-radar) names its own model in behaviors/<role>/instance.json,
    {"example": "<config-example folder>"}: the sources of that model whose type the config lacks and the model's
    options of the role come in (PLN0226). Returns the model ({"config", "instructions"}) for render() to take its
    autonomy and instructions, or None without the file (nothing changes)."""
    ref = read_json(os.path.join(BEHAVIORS_DIR, role, 'instance.json'), None)
    ex = ref.get('example') if isinstance(ref, dict) else None
    if not isinstance(ex, str) or not NAME_RE.fullmatch(ex): return None
    folder = os.path.join(SKILL_DIR, 'config-example', ex)
    src = read_json(os.path.join(folder, 'config.json'), None)
    if not isinstance(src, dict): raise Fail(f'o papel {role} aponta para um modelo sem config.json: {ex}')
    have = {e.get('type') for e in cfg.get('sources') or [] if isinstance(e, dict)}
    cfg['sources'] = list(cfg.get('sources') or []) + [
        e for e in src.get('sources') or [] if isinstance(e, dict) and e.get('type') not in have]
    opts = (src.get('behavior_config') or {}).get(role)
    if isinstance(opts, dict): cfg.setdefault('behavior_config', {}).setdefault(role, opts)
    try:
        with open(os.path.join(folder, 'instructions.md')) as f: instr = f.read()
    except OSError:
        instr = None
    return {'config': src, 'instructions': instr}


def render(a, template):
    """(config dict, instructions text) for the agent `a` from the template folder."""
    cfg = read_json(os.path.join(template, 'config.json'), None)
    if not isinstance(cfg, dict): raise Fail(f'modelo sem config.json valido em {template}')
    try:
        with open(os.path.join(template, 'instructions.md')) as f: instr = f.read()
    except OSError:
        raise Fail(f'modelo sem instructions.md em {template}')
    # without a working folder (only the role on the Time screen, PLN0345) nothing of the template's example project is
    # written as if it were real: `repos` stays empty (= discover from the first task's pr_url, repo_discovery.py)
    name, own_dir = a['name'], (a.get('work_dir') or '').strip()
    work_dir = own_dir or '~'
    projects = [p for p in a.get('projects') or [] if isinstance(p, dict)]
    prefix = str(projects[0].get('prefix') or '') if projects else ''
    from watch_core import behavior_names
    from project_autonomy import table as autonomy_table
    # a role card of a Planou before PLN0295 names the behavior by its old name: the new one is written
    # every column role (PLN0368): Planou's `all_roles` (its roles then hold delegate-to-worker, code-review and
    # acceptance-testing plus the "Tambem cuida de" behaviors, never batch-release), or no role asked (an older Planou):
    # "planou.all_roles" reads review, QA and release on demand and declares the ones this computer can run; release
    # never by default (it grants merge, tag and deploy, and is declared only once the person configures it)
    every = a.get('all_roles') is True or not behavior_names.current(a.get('roles'))
    roles = behavior_names.current(a.get('roles')) or list(DEFAULT_ROLES)
    for r in roles:
        if not NAME_RE.fullmatch(r) or not os.path.isfile(os.path.join(BEHAVIORS_DIR, r, 'BEHAVIOR.md')):
            raise Fail(f'papel desconhecido nesta maquina: {r} (atualize o plugin agent)')
    behaviors = list(dict.fromkeys([BASE_BEHAVIOR] + roles))
    batch = 'batch-release' in behaviors
    repo = slug(os.path.basename(own_dir.rstrip('/')) if own_dir else name)

    # the template's placeholder project (meu-projeto, MPJ) becomes this agent's
    text = json.dumps(cfg, ensure_ascii=False).replace('meu-projeto', repo)
    cfg = json.loads(text)
    cfg['live'] = a.get('mode') == 'live'
    cfg['session'] = {'cwd': work_dir, 'aliases': [name], 'rotate': True}
    cfg['behaviors'] = behaviors
    if not batch:
        (cfg.get('behavior_config') or {}).pop('batch-release', None)
        cfg['hooks'] = [h for h in cfg.get('hooks') or [] if h.get('type') not in ('release_due', 'deploy_log')]
    elif own_dir:
        cfg.setdefault('behavior_config', {}).setdefault('batch-release', {})['repo'] = own_dir
    else:
        br = cfg.setdefault('behavior_config', {}).setdefault('batch-release', {})
        for k in ('repo', 'check_url'): br.pop(k, None)      # the example project's, not this agent's
    models = [m for m in (role_defaults(cfg, r) for r in roles) if m]
    own = models if models and not batch and DEV_BEHAVIOR not in behaviors else []   # not a dev agent at all
    if own and own[0]['instructions']: instr = own[0]['instructions']
    if not cfg.get('behavior_config'): cfg.pop('behavior_config', None)
    # the gh tool of the template points at an example account: the person adds the real one
    cfg['tools'] = [t for t in cfg.get('tools') or [] if not (isinstance(t, dict) and t.get('kind') == 'cli')]
    never = list((cfg.get('autonomy') or {}).get('never') or [])
    can, ask = autonomy_table(a.get('autonomy'), batch)
    if own:                             # the role's own autonomy instead of the dev one (branch, push, PR)
        can, ask = [], []
        for m in own:
            au = m['config'].get('autonomy') or {}
            can += [x for x in au.get('can') or [] if x not in can]
            ask += [x for x in au.get('ask_first') or [] if x not in ask]
            never += [x for x in au.get('never') or [] if x not in never]
    cfg['autonomy'] = {'can': can, 'ask_first': ask, 'never': never}
    base_repo = dict((cfg.get('repos') or [{}])[0])
    if own_dir:
        base_repo.pop('gh_account', None)
        base_repo.update({'path': own_dir, 'name': repo, 'release': 'batch' if batch else 'pr'})
        cfg['repos'] = [base_repo]
    else:
        cfg['repos'] = []
    planou = dict(cfg.get('planou') or {})
    planou['project'] = prefix
    if every: planou['all_roles'] = True
    if not cfg['live']: planou.pop('task_queue', None)       # the queue only runs live (schema warns otherwise)
    cfg['planou'] = planou

    if not own_dir:
        instr = instr.replace('`<path do repositório>/<rules>`',
                              'o arquivo de regras do repositório descoberto (linha `REGRAS` do `--brief`)')
    for k, v in (('<instância>', name), ('<nome>', a.get('display_name') or name), ('<SIGLA>', prefix or '?'),
                 ('<path do repositório>', own_dir or '~/src/<repositório> (descoberto na primeira tarefa)'),
                 ('<rules>', (base_repo.get('rules') or 'CLAUDE.md') if own_dir else 'o arquivo de regras do repositório')):
        instr = instr.replace(k, str(v))
    lines = ['', '## Criado pelo provisionador', '',
             (f'Pedido na tela Time do Planou. Revise o `config.json` (repositório, testes, conta do GitHub) antes de '
              f'ligar{" (a instância nasceu em modo teste)" if not cfg["live"] else ""}.' if own_dir else
              'Pedido na tela Time do Planou, sem pasta de trabalho: o repositório vem do `pr_url` da primeira tarefa '
              '(ou de um link de repositório na tarefa), é clonado em `~/src/<repositório>` com o gh já logado e lido '
              '(`scripts/repo_discovery.py`): regras, comandos de ambiente e `node_dir` ficam no estado da instância '
              '(`data/discovered.json`), nunca no `config.json`. O que a pessoa puser em `repos` ou em '
              '`behavior_config` sempre vence.'), '',
             f'- Papéis: {", ".join(behaviors)}',
             f'- Autonomia no Planou: {a.get("autonomy") or "semi_autonomous"}',
             '- Projetos: ' + (', '.join(f'{p.get("prefix")} ({p.get("name")})' for p in projects) or 'nenhum'), '']
    return cfg, instr.rstrip('\n') + '\n' + '\n'.join(lines)


def run_validate(name):
    """agent.py <name> --validate, in a child without our credential. Fail with the first error lines."""
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, 'agent.py'), name, '--validate'],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        errs = [l[5:].strip() for l in r.stdout.splitlines() if l.startswith('ERRO:')] or \
               (r.stdout.strip().splitlines() + r.stderr.strip().splitlines())[-1:]
        raise Fail('config invalida: ' + '; '.join(errs[:3]))


def write_key(name, key):
    """secrets/planou.env (0600, folder 0700), replacing an older key atomically."""
    d = os.path.join(instance_root(name), 'secrets')
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    write_atomic(os.path.join(d, 'planou.env'), f'PLANOU_AGENT_KEY={key}\n', 0o600)


def key_file(name): return os.path.join(instance_root(name), 'secrets', 'planou.env')


def read_agent_key(name):
    """The agent key of an instance this provisioner made (PLANOU_AGENT_KEY of secrets/planou.env), in memory only."""
    try:
        with open(key_file(name)) as f:
            for line in f:
                if line.startswith('PLANOU_AGENT_KEY='):
                    return line.split('=', 1)[1].strip() or None
    except OSError:
        return None
    return None


def vault_pythons():
    """The Pythons that need libsodium: this provisioner's, and the python3 of the PATH (the shebang of cofre.py) when
    it is another one (the installer's portable Python runs the service; the session's shell runs `cofre`)."""
    out = [sys.executable]
    other = shutil.which('python3')
    if other and os.path.realpath(other) != os.path.realpath(sys.executable): out.append(other)
    return out


ENSURE_SNIPPET = ('import json, sys; sys.path.insert(0, sys.argv[1]); from watch_core import vault; '
                  'print(json.dumps(vault.ensure_pynacl()))')


def ensure_sodium():
    """[(python, state, detail)] of vault.ensure_pynacl for each of vault_pythons(); another Python answers in a process
    of its own (its pip, its tag). Never raises."""
    from watch_core import vault
    out = []
    for py in vault_pythons():
        if py == sys.executable:
            st, why = vault.ensure_pynacl()
        else:
            try:
                r = subprocess.run([py, '-c', ENSURE_SNIPPET, SCRIPTS], capture_output=True, text=True, cwd=SCRIPTS,
                                   timeout=vault.PIP_TIMEOUT_S + 120)
                st, why = json.loads((r.stdout.strip().splitlines() or ['null'])[-1]) or ('failed', 'sem resposta')
            except (OSError, ValueError, TypeError, subprocess.SubprocessError) as e:
                st, why = 'failed', type(e).__name__
        if st == 'installed': log(f'cofre: PyNaCl fixado instalado em {why} ({py})')
        out.append((py, st, why))
    return out


VAULT_NOTE_STATUSES = ('terminal_open', 'runner_up')
NOTE_RE = re.compile(r'(^|; )cofre: .*$')


def vault_note(name):
    """What the employee's page should say about the vault on this computer (data/provisioned.json "vault" "note"), or
    None: today only a computer without libsodium nor pip."""
    m = marker(name) if name else None
    v = m.get('vault') if isinstance(m, dict) and isinstance(m.get('vault'), dict) else {}
    return v.get('note') or None


def base_detail(detail):
    """A reported detail without the vault note at its end."""
    return NOTE_RE.sub('', detail or '') or None


def link_cofre():
    """~/.local/bin/cofre -> scripts/cofre.py of this copy (the stable skill link when the service runs from it), when
    nothing else holds the name (PLN1253): `cofre run` and the git credential helper by name."""
    try:
        import cofre
        cofre.link_command(os.path.join(SCRIPTS, 'cofre.py'))
    except Exception:
        pass


# ---------------------------------------------------------------- what the person edits lives in the workspace (PLN0410)

def workspace_of(cfg, name):
    """The instance's workspace by the one rule, paths.workspace_for (PLN0982: the key "workspace", else
    ~/WorkWatch/{instance} for every instance; null or "" turns it off), but without its exit. None without one, or
    when it is not absolute (--validate says so)."""
    import paths
    try: return paths.workspace_for(cfg, name)
    except ValueError: return None


def session_cwd(work_dir):
    """The folder the session opens in: the cwd that goes to agents.json, expanded."""
    cwd = os.path.expanduser(work_dir or '~')
    return cwd.rstrip('/') if len(cwd) > 1 else cwd


# Claude Code shortens a long project folder name and adds a hash to it; past this (conservative) length the name
# computed here may not be the one the session reads, so the memory is not linked
PROJECT_NAME_MAX = 200


def memory_dir(cwd):
    """Claude Code's memory of the sessions opened in `cwd`: <claude dir>/projects/<cwd with every character that is not
    a letter or a digit as ->/memory. The folder is Claude Code's, not the plugin's: it follows the cwd. None when the
    name is too long to be sure of (PROJECT_NAME_MAX)."""
    from watch_core.config import claude_dir
    project = re.sub(r'[^A-Za-z0-9]', '-', cwd)
    if len(project) > PROJECT_NAME_MAX: return None
    return os.path.join(claude_dir(), 'projects', project, 'memory')


def cwd_shared(name, cwd):
    """The name of another agent of this machine whose session opens in the same folder (and so shares the memory);
    '?' when the team list cannot be read. None when the folder is only this agent's."""
    import team_agents
    try:
        for a in team_agents.all_agents():
            if a['name'] != name and os.path.realpath(a['cwd']) == os.path.realpath(cwd): return a['name']
    except (team_agents.AgentsError, OSError, ValueError, KeyError, TypeError):
        return '?'
    return None


def prepare_workspace(name, cfg, work_dir):
    """Before the instance folder exists: makes in the workspace what the person edits from there (config/, memory/
    and handoff.md) and returns the links to make, {link: target}. State, secrets and cache never go there. Nothing
    without a workspace. Never overwrites: a config/ there that already holds config.json or instructions.md (an
    employee of the same name removed earlier: removal leaves the workspace) is not taken, the config stays in the
    instance folder; an existing memory/ or handoff.md is linked as it is. The memory only when the session opens in a
    folder of its own (not the home folder, no other agent there) where Claude Code never opened a session (no
    projects/<cwd>/ yet: the memory of sessions opened there by hand is not taken) and whose name is short enough to be
    sure of. A workspace that cannot be written (a drive not mounted) leaves the instance as before."""
    ws = workspace_of(cfg, name)
    if not ws: return {}
    root = instance_root(name)
    rws, rroot = os.path.realpath(ws), os.path.realpath(root)
    if rws == rroot or rws.startswith(rroot + os.sep) or rroot.startswith(rws + os.sep):
        log(f'{name}: pasta de trabalho {ws} dentro da instancia (ou o contrario); config, memoria e handoff ficam onde estao')
        return {}
    links, notes = {}, []
    try:
        os.makedirs(ws, exist_ok=True)
        conf = os.path.join(ws, 'config')
        if any(os.path.lexists(os.path.join(conf, f)) for f in ('config.json', 'instructions.md')):
            notes.append(f'{conf} ja tem config de antes: o config fica em {root}/config')
        elif os.path.lexists(conf) and not os.path.isdir(conf):
            notes.append(f'{conf} existe e nao e pasta: o config fica em {root}/config')
        else:
            os.makedirs(conf, exist_ok=True)
            links[os.path.join(root, 'config')] = conf
        hand = os.path.join(ws, 'handoff.md')
        if not os.path.lexists(hand):
            with open(hand, 'x'): pass                   # 'x': never over a file that showed up meanwhile
        if os.path.isfile(hand): links[os.path.join(root, 'data', 'handoff.md')] = hand
        else: notes.append(f'{hand} nao e arquivo: o handoff fica em {root}/data')
        cwd = session_cwd(work_dir)
        other = None if cwd == home() else cwd_shared(name, cwd)
        mem, wmem = memory_dir(cwd), os.path.join(ws, 'memory')
        if cwd == home():
            notes.append('a sessao abre na pasta pessoal (memoria de todas as sessoes de la): a memoria fica onde esta')
        elif other:
            notes.append(f'a sessao abre em {tilde(cwd) or cwd}, a mesma pasta de {other}: a memoria fica onde esta')
        elif not mem:
            notes.append(f'o caminho {tilde(cwd) or cwd} e longo demais para saber a pasta da sessao: a memoria fica '
                         f'onde esta')
        elif os.path.lexists(mem):
            notes.append(f'{mem} ja existe: a memoria fica onde esta')
        elif os.path.lexists(os.path.dirname(mem)):
            notes.append(f'ja houve sessao em {tilde(cwd) or cwd} ({os.path.dirname(mem)}): a memoria fica onde esta')
        elif os.path.lexists(wmem) and not os.path.isdir(wmem):
            notes.append(f'{wmem} existe e nao e pasta: a memoria fica onde esta')
        else:
            os.makedirs(wmem, exist_ok=True)
            links[mem] = wmem
    except OSError as e:
        log(f'{name}: pasta de trabalho {ws} indisponivel ({e.__class__.__name__}); config, memoria e handoff ficam '
            f'no lugar de sempre')
        return {}
    for n in notes: log(f'{name}: {n}')
    return links


def link_workspace(name, links):
    """The links prepare_workspace asked for, at their places of origin (config/ as a link to the folder, so the
    atomic writes of the Papel tab, a temporary file and a rename inside config/, keep working). Never replaces what
    is there; a link that fails is told and the rest goes on (the file stays where it was)."""
    made = []
    for link, target in links.items():
        try:
            if os.path.lexists(link):
                if not (os.path.islink(link) and os.path.realpath(link) == os.path.realpath(target)):
                    log(f'{name}: {link} ja existe; nao troquei pelo link para {target}')
                continue
            os.makedirs(os.path.dirname(link), exist_ok=True)
            os.symlink(target, link)
            made.append(os.path.basename(link) + ('/' if os.path.isdir(target) else ''))
        except OSError as e:
            log(f'{name}: nao consegui o link {link} -> {target} ({e.__class__.__name__})')
    if made:
        log(f'{name}: {", ".join(made)} na pasta de trabalho {os.path.dirname(next(iter(links.values())))}, com link '
            f'no lugar de origem')


def pid_alive(pidfile, arg=None):
    """runner.pid names a live runner.sh (with `arg` among its arguments, for an instance of the agent plugin)."""
    try:
        with open(pidfile) as f: pid = f.read().strip()
        if not pid.isdigit(): return False
        with open(f'/proc/{pid}/cmdline', 'rb') as f: argv = f.read().split(b'\0')
    except OSError:
        return False
    return any(x.endswith(b'runner.sh') for x in argv) and (arg is None or arg.encode() in argv)


def runner_alive(name):
    return pid_alive(os.path.join(instance_root(name), 'cache', 'runner', 'runner.pid'), name)


def stop_runner(cfg, name):
    if not runner_alive(name): return
    r = subprocess.run(['bash', cfg['runner'], name, 'stop'], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=90)
    if r.returncode != 0 or runner_alive(name):
        raise Fail(f'nao consegui parar o runner de {name}')


# ---------------------------------------------------------------- the session without VS Code (PLN0296)

def tmux_socket(name): return f'agent-{name}'


# per terminal_open cycle: the fallback was tried (fallback_at), it opened the tmux (fallback), the timeout was told
CYCLE_KEYS = ('fallback_at', 'fallback', 'no_session_told')


def boot_id():
    """Which boot of this machine (Linux and WSL: the kernel's boot_id; macOS: kern.boottime); None when unknown.
    PROVISIONER_BOOT_ID: tests."""
    if os.environ.get('PROVISIONER_BOOT_ID'): return os.environ['PROVISIONER_BOOT_ID']
    try:
        with open('/proc/sys/kernel/random/boot_id') as f: return f.read().strip() or None
    except OSError: pass
    try:
        r = subprocess.run(['sysctl', '-n', 'kern.boottime'], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=5)
        return (r.stdout.strip() or None) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


STALE_CODE = 'session_stale'


def wake_mark(folder):
    """(epoch, session pid, its start time) of cache/runner/woke.at (runner.sh marca_acordada: the runner left for the
    session to relaunch it); None when there is none or it cannot be read."""
    try:
        with open(os.path.join(folder, 'woke.at')) as f: parts = f.read().split()
        at, spid, sstart = int(parts[0]), int(parts[1]), int(parts[2])
    except (OSError, ValueError, IndexError):
        return None
    return (at, spid, sstart) if at > 0 else None


def session_alive(spid, sstart):
    """The session process the runner watched is still up: True or False, by pid and start time (a recycled pid is
    another process); None when the runner did not know it or this system has no /proc."""
    if spid <= 0 or sstart <= 0 or not os.path.isdir('/proc/self'): return None
    try:
        with open(f'/proc/{spid}/stat') as f: st = f.read()
    except OSError:
        return False
    fields = st.rsplit(') ', 1)[-1].split()        # from the state on, as runner.sh pstat
    return len(fields) > 19 and fields[0] != 'Z' and fields[19] == str(sstart)


def transcript_busy(root, at, now, window):
    """The session wrote its transcript (cache/planou/transcript.path, the runner's pump) after the wake and within
    `window` seconds: it is working on a long turn, not stopped (also when its process could not be checked)."""
    try:
        with open(os.path.join(root, 'cache', 'planou', 'transcript.path')) as f: path = f.read().strip()
        m = os.path.getmtime(path) if path else 0
    except OSError:
        return False
    return m > at and now - m < window


def instance_hours(root):
    """(tz_hours, business_hours) of the instance's config, with the config's defaults (-3, [8, 19])."""
    tz, hours = -3.0, (8, 19)
    for p in (os.path.join(root, 'config', 'config.json'), os.path.join(root, 'config.json')):
        if not os.path.isfile(p): continue
        try:
            import schema
            c = schema.load(p)
            tz = float(c.get('tz_hours', tz))
            bh = c.get('business_hours')
            if isinstance(bh, (list, tuple)) and len(bh) == 2: hours = (float(bh[0]), float(bh[1]))
        except Exception:
            pass
        break
    return tz, hours


def in_work_hours(now, tz, hours):
    t = datetime.fromtimestamp(now, timezone(timedelta(hours=tz)))
    return t.weekday() < 5 and hours[0] <= t.hour + t.minute / 60 < hours[1]


def since_text(at, tz, now):
    """HH:MM of the wake in the instance's time; DD/MM HH:MM when it was on another day."""
    z = timezone(timedelta(hours=tz))
    t, n = datetime.fromtimestamp(at, z), datetime.fromtimestamp(now, z)
    return t.strftime('%H:%M') if t.date() == n.date() else t.strftime('%d/%m %H:%M')


def stale_texts(name, at, alive_session, tz, now):
    """Title and context of the alert: only the instance, times, the session state and the command (no source text)."""
    since = since_text(at, tz, now)
    run = session_cmd(name)[1]
    title = f'sessão de {name} parada desde {since}: abra de novo com {run}'
    mins = int((now - at) // 60)
    if alive_session is False:
        why = 'o Claude Code dessa sessão não está mais aberto (caiu ou foi fechado).'
    elif alive_session:
        why = (f'a sessão segue aberta, mas não relançou o runner em {mins} min e está parada (travada ou esperando '
               'uma permissão). Veja a janela dela; se não responder, feche-a.')
    else:
        why = 'não deu para saber se a sessão do Claude Code ainda está aberta.'
    context = (f'O runner de {name} acordou a sessão às {since} e ninguém o relançou desde então: {why} '
               f'Para retomar, abra o funcionário de novo num terminal do computador com {run} '
               f'(ou team {name}). O alerta sai sozinho quando o runner voltar.')
    return title, context


def session_cmd(name):
    """(argv to see the tmux session, the command that opens the employee's window) as text for the card."""
    return f'tmux -L {tmux_socket(name)} attach -t {name}', f'planou-agent {name}'


def launcher():
    """The `team` launcher: the stub in ~/.local/bin (the plugin copy in use) or team.sh next to this file."""
    stub = home('.local', 'bin', 'team')
    return stub if os.path.isfile(stub) and os.access(stub, os.X_OK) else os.path.join(SCRIPTS, 'team.sh')


def session_state(name):
    """'held' (a `team <name>` holds the launcher's lock: VS Code opened late, or someone ran it by hand), 'free', or
    'unknown' (the lock could not be read)."""
    try:
        import team_lock
        return 'free' if team_lock.status(name)[0] == 'free' else 'held'
    except Exception:
        return 'unknown'


def session_held(name):
    """True when held; unknown counts as held too (never a reason to start a second session)."""
    return session_state(name) != 'free'


def tmux_has(name):
    tmux = shutil.which('tmux')
    if not tmux: return False
    r = subprocess.run([tmux, '-L', tmux_socket(name), 'has-session', '-t', name], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    return r.returncode == 0


def start_session(name):
    """Opens `team <name>` in a detached tmux. True: the session is up (or already was). Under systemd the tmux server
    goes in a scope of its own: in this service's cgroup a restart (Restart=always, the exit 75 of a new version) would
    kill it. A login shell gives it the user's PATH (claude)."""
    tmux = shutil.which('tmux')
    if not tmux: return False
    if tmux_has(name): return True
    argv = [tmux, '-L', tmux_socket(name), 'new-session', '-d', '-s', name, '-x', '200', '-y', '50',
            'bash', '-lc', 'umask 022; exec bash "$0" "$@"', launcher(), name]   # not the service's UMask=0077
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30,
              start_new_session=True)
    if os.environ.get('INVOCATION_ID') and shutil.which('systemd-run'):
        r = subprocess.run(['systemd-run', '--user', '--scope', '--quiet', '--collect',
                            f'--unit=agent-session-{name}-{int(time.time())}'] + argv, **kw)
        if r.returncode == 0: return True
        log(f'aviso: systemd-run nao abriu a sessao de {name} ({one_line(r.stderr, 120)}); tento sem ele')
    r = subprocess.run(argv, **kw)
    if r.returncode != 0: log(f'aviso: tmux nao abriu a sessao de {name} ({one_line(r.stderr, 120)})')
    return r.returncode == 0


def close_session(name, why='pausado pelo Planou'):
    """Closes the session of a paused, removed or archived employee. Its window (`planou-agent <name>`, holding the
    launcher's lock) gets ~/.config/team/<name>.restart with the reason and closes it itself (PLN0297); the tmux session
    this provisioner opened (session_fallback tmux) is killed. Nothing open: nothing."""
    if session_held(name):
        try:
            os.makedirs(team_dir(), exist_ok=True)
            write_atomic(os.path.join(team_dir(), f'{name}.restart'), why + '\n', 0o644)
            log(f'{name}: janela do funcionario avisada ({why})')
        except OSError as e:
            log(f'aviso: {name}: nao consegui avisar a janela ({e.__class__.__name__})')
    if not tmux_has(name): return
    subprocess.run([shutil.which('tmux'), '-L', tmux_socket(name), 'kill-server'], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    log(f'{name}: sessao do terminal (tmux) fechada')


def snapshot(cfg):
    cmd = cfg.get('snapshot_cmd')
    if not cmd: return
    argv = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
    if not argv or not shutil.which(os.path.expanduser(argv[0])):
        log(f'aviso: {argv[0] if argv else "snapshot_cmd"} nao encontrado; sigo sem config-snapshot'); return
    try:
        r = subprocess.run([os.path.expanduser(argv[0])] + argv[1:], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        if r.returncode: log(f'aviso: config-snapshot saiu com {r.returncode}; sigo')
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f'aviso: config-snapshot falhou ({e.__class__.__name__}); sigo')


# ---------------------------------------------------------------- adopted agents (PLN0188)

MAX_INVENTORY = 200            # Planou's limit per inventory


def stop_verb(script):
    """How `script` (a runner.sh of a plugin of its own) is stopped: the label of its `case "$1" in` that says stop.
    job-scout takes `stop`; travel-agent only `--stop` (a bare `stop` there would START a runner). None: unknown."""
    try:
        with open(script) as f: text = f.read()
    except OSError:
        return None
    labels = set()
    for block in re.findall(r'case "\$1" in(.*?)\besac\b', text, re.S):
        for lab in re.findall(r'^\s*([^\s()#][^)\n]*)\)', block, re.M):
            labels.update(x.strip() for x in lab.split('|'))
    return 'stop' if 'stop' in labels else '--stop' if '--stop' in labels else None


def runner_of(name, cfg, entries):
    """The runner of a machine agent, from team_agents.resolve: {'script', 'stop' (argv after the script), 'pid' (its
    runner.pid), 'arg'}. The agent plugin's runner.sh for its instances; else <skill>/scripts/runner.sh of the skill the
    agent opens with (job-scout, travel-agent), with its folder as team_status finds it. None: no runner known."""
    import team_agents, team_status
    a = team_agents.resolve(name, entries)
    if not a: return None
    entry = next((e for e in entries if e.get('name') == name), None)
    folder = team_status.runner_dir(a, entry)
    if a['agent_plugin']:
        return {'script': cfg['runner'], 'stop': [name, 'stop'], 'pid': os.path.join(folder, 'runner.pid'), 'arg': name}
    skill = (a.get('skill') or name).split()[0]
    if not NAME_RE.fullmatch(skill) or not folder: return None
    script = home('.claude', 'skills', skill, 'scripts', 'runner.sh')
    verb = stop_verb(script)
    # no stop known (chief-of-staff): its runner is still seen, it is just never stopped from here
    return {'script': script if verb else None, 'stop': [verb] if verb else None, 'pid': os.path.join(folder, 'runner.pid'),
            'arg': None}


def stop_adopted(r, name):
    """Stops an adopted agent's runner with its own runner.sh (the session and its config are left alone). An agent
    plugin instance whose runner is already down still gets the stop (fast and idempotent): it leaves the
    cache/runner/runner.stopped mark, so the session's Stop hook (stop_guard.py, PLN0383) never relaunches a runner
    turned off in Planou; when the stop fails, the mark is written here."""
    if not r: return
    if not pid_alive(r['pid'], r['arg']):
        if r['arg']: mark_stopped(r)
        return
    if not r['script']: raise Fail(f'nao sei parar o runner de {name}; pare pela sessao dele')
    p = subprocess.run(['bash', r['script'], *r['stop']], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=90)
    if p.returncode != 0 or pid_alive(r['pid'], r['arg']):
        raise Fail(f'nao consegui parar o runner de {name}')


def mark_stopped(r):
    try:
        p = subprocess.run(['bash', r['script'], *r['stop']], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=90)
        ok = p.returncode == 0
    except (OSError, subprocess.SubprocessError): ok = False
    d = os.path.dirname(r['pid'])
    if ok and os.path.exists(os.path.join(d, 'runner.stopped')): return
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'runner.stopped'), 'w') as f: f.write(time.strftime('%Y-%m-%dT%H:%M:%S') + '\n')


def tilde(path):
    """~ for the home folder (Planou shows the folder and takes only ~/... or /...)."""
    h = home()
    p = str(path or '')
    if p == h: return '~'
    if p.startswith(h + '/'): return '~' + p[len(h):]
    return p if p.startswith('/') else None


# ---------------------------------------------------------------- employees that left this computer (PLN0205)

def listed_ids(body):
    """The agent ids of a valid answer of GET /provisioner/agents, or None when the answer is out of shape (then nobody
    counts as gone: an empty or broken answer must never look like "every employee left")."""
    if not isinstance(body, dict) or not isinstance(body.get('agents'), list): return None
    ids = set()
    for a in body['agents']:
        if not isinstance(a, dict) or not isinstance(a.get('agent_id'), str) or not a['agent_id']: return None
        ids.add(a['agent_id'])
    return ids


def own_instances():
    """(name, agent id) of every instance in ~/.config/agent with this provisioner's marker (data/provisioned.json)."""
    try: names = sorted(os.listdir(agent_base()))
    except OSError: return []
    out = []
    for name in names:
        if not NAME_RE.fullmatch(name): continue
        m = marker(name)
        if isinstance(m, dict) and isinstance(m.get('agent_id'), str) and m['agent_id']:
            out.append((name, m['agent_id']))
    return out


# ---------------------------------------------------------------- one pass

class Provisioner:
    def __init__(self, cfg, api):
        self.cfg, self.api = cfg, api
        self.state_file = prov_dir('data', 'state.json')
        self.moving = set()                 # instances in a hosted move (PLN1386, move_origin.py)
        self.state = read_json(self.state_file, {})
        if not isinstance(self.state, dict): self.state = {}

    def save_state(self):
        write_atomic(self.state_file, json.dumps(self.state, ensure_ascii=False, indent=1) + '\n', 0o600)

    def report(self, a, status, detail=None):
        """Only on a change: Planou keeps a history and limits calls per minute. terminal_open and runner_up carry the
        vault note at the end of the detail (vault_note), while it lasts."""
        base = one_line(detail) if detail else None
        note = vault_note(a.get('name')) if status in VAULT_NOTE_STATUSES else None
        detail = one_line(f'{base}; {note}' if base and note else (base or note)) if (base or note) else None
        if a.get('status') == status and (a.get('detail') or None) == detail: return
        self.api.report(a['agent_id'], status, detail)
        opened = status == 'terminal_open' and a.get('status') != 'terminal_open'
        a['status'], a['detail'] = status, detail
        log(f'{a["name"]}: {status}' + (f' ({detail})' if detail else ''))
        # the clock of "no session came up": only a live terminal_open this provisioner asked for (a test-mode instance
        # never starts its runner, and an adopted agent Planou lists as terminal_open was not opened by us)
        aid = str(a['agent_id'])
        st = self.state.get(aid) or {}
        if opened and base is None:
            st['terminal_open_at'] = int(time.time())
            for k in CYCLE_KEYS: st.pop(k, None)
        elif status != 'terminal_open':
            for k in ('terminal_open_at',) + CYCLE_KEYS: st.pop(k, None)
        # the tmux this provisioner opened, kept through runner_up so a reboot can bring it back (after_reboot)
        if status not in ('terminal_open', 'runner_up'): st.pop('tmux_boot', None)
        if st: self.state[aid] = st
        else: self.state.pop(aid, None)

    def no_session(self, a, adopted=False):
        """terminal_open without the runner. For an instance of ours, after session_fallback_s with nobody holding the
        launcher's lock (no VS Code opened `team <name>`), the session goes up in a detached tmux (PLN0296) and the card
        says so. After session_timeout_s (since the fallback, or since the terminal was asked for when there was none)
        the same status goes again with what to run. Once: the inventory answer has no `detail` to compare with."""
        aid, name = str(a['agent_id']), a['name']
        st = self.state.get(aid) or {}
        opened = st.get('terminal_open_at')
        if not opened or st.get('no_session_told'): return
        if (not adopted and not st.get('fallback_at') and self.cfg['session_fallback'] == 'tmux'
                and ours(name, aid)):
            if since(opened) < self.cfg['session_fallback_s']: return
            st['fallback_at'] = int(time.time())
            self.state[aid] = st
            if not session_held(name) and start_session(name):
                st['fallback'] = 'tmux'
                boot = boot_id()
                if boot: st['tmux_boot'] = boot
                return self.report(a, 'terminal_open', FALLBACK_UP.format(see=session_cmd(name)[0]))
        base = st.get('fallback_at') if st.get('fallback') else opened
        if since(base) < self.cfg['session_timeout_s']: return
        see, run = session_cmd(name)
        if st.get('fallback'): detail = FALLBACK_NO_RUNNER.format(see=see, run=run)
        elif session_state(name) == 'held': detail = WINDOW_OPEN_NO_LOGIN   # only when sure; unknown keeps NO_SESSION
        else: detail = NO_SESSION.format(run=run)
        self.report(a, 'terminal_open', detail)
        st['no_session_told'] = True
        self.state[aid] = st

    def after_reboot(self, a, status):
        """The machine restarted since this provisioner opened the employee's tmux (PLN0296): the session and the runner
        died with it and no VS Code is there to open `team <name>` again. Once per boot, the terminal is asked for again
        (`terminal_open`, a fresh clock): VS Code gets session_fallback_s, then the tmux goes up as on the first time. A
        runner, a held lock or a tmux already there (VS Code or a person took over) only forgets the mark. True: done."""
        aid, name = str(a['agent_id']), a['name']
        st = self.state.get(aid) or {}
        opened = st.get('tmux_boot')
        if not opened: return False
        boot = boot_id()
        if not boot or boot == opened: return False
        st.pop('tmux_boot')
        if st: self.state[aid] = st
        else: self.state.pop(aid, None)
        if (runner_alive(name) or tmux_has(name) or session_held(name) or a.get('mode') != 'live'
                or self.cfg['session_fallback'] != 'tmux' or not ours(name, aid)):
            return False
        log(f'{name}: o computador reiniciou e a sessao do terminal (tmux) nao voltou; peco o terminal de novo')
        if status == 'terminal_open':                   # a fresh clock, as a new terminal_open gets in report()
            st['terminal_open_at'] = int(time.time())
            for k in CYCLE_KEYS: st.pop(k, None)
            self.state[aid] = st
        self.report(a, 'terminal_open')
        return True

    def pass_once(self):
        body = self.api.agents_body()       # a network error or a 401/403 leaves here: nothing below runs
        self.moves()                        # PLN1386: before the agents, so handle() knows who is moving
        listed = body.get('agents') if isinstance(body, dict) else None
        for a in listed if isinstance(listed, list) else []:
            if not isinstance(a, dict) or not a.get('agent_id'): continue
            try:
                self.handle(a)
            except Fail as e:
                self.fail(a, str(e))
            except ApiError as e:
                if e.status in (401, 403): raise
                self.fail(a, f'o Planou recusou ({e.status} {e.code})')
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                self.fail(a, f'falha local ({e.__class__.__name__})')
        self.departed(listed_ids(body))     # before the inventory: an archived instance is no longer on this machine
        self.inventory()
        self.save_state()

    def moves(self):
        """PLN1386: the hosted move from this computer (move_origin.py). Never stops a pass."""
        try:
            import move_origin
            self.moving = move_origin.MoveOrigin(self, sys.modules[__name__]).run()
        except Exception as e:              # a bug in the move never stops the provisioning of the others
            log(f'aviso: mudancas: falha inesperada ({e.__class__.__name__}: {one_line(e, 120)})')
            # who is moving comes from the records, never from a pass before (move_origin may be what failed to load)
            recs = self.state.get('moves')
            self.moving = {r.get('name') for r in recs.values() if isinstance(r, dict) and isinstance(r.get('name'), str)
                           and r.get('phase') in ('exporting', 'retry', 'sent')} if isinstance(recs, dict) else set()

    # ------------------------------------------------------------ employees that left this computer (PLN0205)

    def departed(self, ids):
        """Archives each instance of ours whose employee the valid list no longer has. ids None: the list was out of
        shape, nothing is archived. One instance that cannot be archived now (a runner that does not stop, a broken
        agents.json) stays as it is and is tried again on the next pass; the others go on."""
        if ids is None:
            log('aviso: lista do Planou fora do formato; nenhuma instancia arquivada nesta volta'); return
        for name, aid in own_instances():
            if aid in ids: continue
            try:
                self.archive(name, aid)
            except Fail as e:
                log(f'{name}: saiu deste computador, mas {e}; tento de novo na proxima volta')
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                log(f'{name}: saiu deste computador, mas nao consegui arquivar ({e.__class__.__name__}); tento de novo')

    def archive(self, name, aid):
        """Stops the runner, takes the entry out of agents.json and moves the instance (and its .session) to departed/,
        without the secrets (the key was revoked when the employee left). Planou is not told: the row is another
        computer's now (a report here would be 404)."""
        root = instance_root(name)
        stop_runner(self.cfg, name)
        close_session(name, 'saiu deste computador')
        if os.path.lexists(self.cfg['agents_file']):     # no team list at all: no entry to take out
            set_agent_entry(self.cfg['agents_file'], name, None)
        shutil.rmtree(os.path.join(root, 'secrets'), ignore_errors=True)
        dest = prov_dir('departed', f'{name}-{datetime.now().strftime("%Y%m%d%H%M%S")}')
        base, n = dest, 1
        while os.path.lexists(dest): dest, n = f'{base}~{n}', n + 1        # left twice in the same second
        os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
        shutil.move(root, dest)
        sess = os.path.join(team_dir(), name + '.session')
        if os.path.isfile(sess): shutil.move(sess, os.path.join(dest, name + '.session'))
        self.state.pop(aid, None)
        log(f'{name}: o funcionario saiu deste computador; runner parado, fora do agents.json e instancia arquivada em '
            f'{dest} (sem os segredos)')

    # ------------------------------------------------------------ adopted agents (PLN0188)

    def machine(self):
        """(entries of agents.json, effective agents of the machine), or None when agents.json cannot be read (then no
        inventory goes: an empty one would make Planou think every agent left the machine)."""
        import team_agents
        try:
            entries, _ = team_agents.load()
            return entries, team_agents.all_agents(entries)
        except team_agents.AgentsError as e:
            log(f'aviso: inventario nao enviado: {one_line(e)}')
            return None

    def runner_state(self, name, alive, enabled, known):
        """up; stopped when turned off (or no runner known); crashed only after two passes in a row without the runner
        (a relaunch after a tick takes a moment); in between, the last state told."""
        st = self.state.setdefault('runners', {}).setdefault(name, {})
        if alive:
            st['misses'], state = 0, 'up'
        else:
            st['misses'] = int(st.get('misses') or 0) + 1
            if not enabled or not known: state = 'stopped'
            elif st['misses'] >= 2: state = 'crashed'
            else: state = st.get('last') or 'stopped'
        st['last'] = state
        return state

    def inventory(self):
        m = self.machine()
        if m is None: return
        entries, agents = m
        items, found, live = [], {}, {}
        for a in agents[:MAX_INVENTORY]:
            name = a['name']
            if not NAME_RE.fullmatch(name) or name in found: continue
            r = runner_of(name, self.cfg, entries)
            alive = bool(r) and pid_alive(r['pid'], r['arg'])
            # an instance missing from agents.json is not opened by the extension: it counts as turned off
            on = a['enabled'] and a.get('listed', True)
            a['enabled'] = on
            item = {'name': name, 'runner': self.runner_state(name, alive, on, bool(r)), 'enabled': on}
            wd = tilde(a.get('cwd'))
            if wd and len(wd) <= 300 and '..' not in wd.split('/'): item['work_dir'] = wd
            items.append(item)
            found[name] = (a, r)
            live[name] = alive
        runners = self.state.get('runners') or {}
        for gone in [n for n in runners if n not in found]: runners.pop(gone)
        self.moved_away(found)
        self.stale_wakes(found, live)
        try:
            answer = self.api.inventory(items)
        except ApiError as e:
            if e.status in (401, 403): raise
            if e.status == 404: return                   # a Planou before PLN0188: nothing to adopt
            log(f'aviso: inventario recusado ({e})'); return
        for a in answer.get('agents') or []:
            if not isinstance(a, dict) or a.get('name') not in found or not a.get('agent_id'): continue
            try:
                self.adopted(a, *found[a['name']])
            except Fail as e:
                self.fail(a, str(e))
            except ApiError as e:
                if e.status in (401, 403): raise
                log(f'{a["name"]}: o Planou recusou ({e})')
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                self.fail(a, f'falha local ({e.__class__.__name__})')

    # ------------------------------------------------------------ a session that never relaunched its runner (PLN1367)

    def stale_wakes(self, found, live, now=None):
        """Each agent plugin instance of the machine through stale_wake; one that left the machine loses its record.
        Never raises: this is a notice, the inventory goes on whatever happens here."""
        for key in ('stale_wake', 'stale_quiet'):
            told = self.state.get(key)
            if isinstance(told, dict):
                for gone in [n for n in told if n not in found]: told.pop(gone)
        for name, (a, r) in found.items():
            if not r or r.get('arg') != name: continue          # only the agent plugin's runner leaves woke.at
            try:
                self.stale_wake(name, os.path.dirname(r['pid']), live.get(name, False), a.get('enabled', False), now)
            except Exception as e:
                log(f'{name}: aviso de sessao parada nao conferido ({e.__class__.__name__})')

    def stale_wake(self, name, folder, alive, on, now=None):
        """PLN1367: the runner left for the session to relaunch it (a wake or a cycle: cache/runner/woke.at) and, for
        stale_wake_s (an hour), nobody did: Claude Code fell (no Stop hook runs then) or the session stopped. Nobody
        inside the session can tell, so this pass does, in the instance's business hours (business_hours, Mon to Fri, in
        its tz_hours), with one high alert under the instance's own key: "sessão de <name> parada desde HH:MM" and the
        command that opens it again. A live session that wrote its transcript in the last stale_busy_s is on a long turn,
        not stopped: not yet. Never for a runner stopped on purpose (runner.stopped: a stop, a pause, a move) nor one that
        gave up on the memory (mem_desistiu: its own alert said so), nor an instance turned off. One alert per wake (the
        ref is the wake's time: a retry after a fall between the call and the saved state gets the same ask back). When
        the runner is up again (or a newer wake replaced that one), the alert is withdrawn ("voltou"); so is one whose
        agent was, after it, stopped on purpose, turned off or left by the memory guard ("parado"): nobody is expected
        to open that session again. The record stays (code gone, `parado` counts the withdrawals) while that lasts, so
        nothing is sent twice; turned on again with that same wake still unanswered by a runner, it alerts anew under a
        ref of its own (Planou answers a known ref with the same ask, by then cancelled: nobody would see it), but only
        stale_wake_s after the last pass that saw it quiet (state stale_quiet: the wake and that pass), so the session
        turned on again has the same hour to come up as after a wake; this holds too for an agent quiet before any
        alert. An alert already answered (Ciente: the withdrawal gets 409) is not counted as withdrawn and is never
        raised again for that wake (`ciente`)."""
        now = time.time() if now is None else now
        told_all = self.state.setdefault('stale_wake', {})
        told = told_all.get(name)
        mark = wake_mark(folder)
        quiet = not on or any(os.path.exists(os.path.join(folder, f)) for f in ('runner.stopped', 'mem_desistiu'))
        quiet_all = self.state.get('stale_quiet') if isinstance(self.state.get('stale_quiet'), dict) else {}
        if alive or not mark: quiet_all.pop(name, None)
        elif quiet: self.state['stale_quiet'] = {**quiet_all, name: [mark[0], int(now)]}
        again = 0
        if told:
            if alive or not mark or mark[0] != told.get('mark'):
                if self.stale_withdraw(name, told, now, 'voltou'): told_all.pop(name, None)
                return
            if quiet:
                if told.get('code'):
                    done = self.stale_withdraw(name, told, now, 'parado')
                    if done == 'answered': told.update(code=None, ciente=True)     # Ciente: never again for this wake
                    elif done: told.update(code=None, parado=(told.get('parado') or 0) + 1)
                return
            again = told.get('parado') or 0
            # told and still open, answered with Ciente, or never to be sent (refused)
            if told.get('code') or told.get('ciente') or not again: return
        if alive or quiet or not mark: return
        at, spid, sstart = mark
        q = quiet_all.get(name)
        since = max(at, q[1]) if isinstance(q, list) and len(q) == 2 and q[0] == at else at
        if now - since < self.cfg['stale_wake_s']: return       # an hour from the wake, or from being turned on again
        root = instance_root(name)
        tz, hours = instance_hours(root)
        if not in_work_hours(now, tz, hours): return
        alive_session = session_alive(spid, sstart)
        if alive_session is not False and transcript_busy(root, at, now, self.cfg['stale_busy_s']): return
        code = self.stale_alert(name, root, at, alive_session, tz, now, again)
        if code is not None:
            told_all[name] = {'mark': at, 'code': code or None, 'at': int(now), **({'parado': again} if code and again else {})}

    def stale_alert(self, name, root, at, alive_session, tz, now, again=0):
        """Raises the alert. The ask code; '' when it will never go (no Planou for this instance, or Planou refused it);
        None when it is worth trying again on the next pass (network, 5xx, 429)."""
        from watch_core import planou as pl
        try:
            pl.configure_agent(name, root)
            if not pl.active(): return ''
            title, context = stale_texts(name, at, alive_session, tz, now)
            res = pl.raise_alert(title, STALE_CODE, 'high', context, None, f'sessao-parada:{at}' + (f':{again}' if again else ''))
            code = str((res or {}).get('code') or '')
            log(f'{name}: sessao parada desde {since_text(at, tz, now)}; alerta {code or "(sem codigo)"} no Planou')
            return code
        except pl.PlanouError as e:
            if e.status == 0 or e.status == 429 or e.status >= 500:
                log(f'{name}: alerta de sessao parada fica para a proxima volta ({e.status} {e.code})')
                return None
            log(f'{name}: o Planou recusou o alerta de sessao parada ({e.status} {e.code})')
            return ''

    def stale_withdraw(self, name, told, now, reason='voltou'):
        """The runner is back or a newer wake replaced the one told ("voltou"), or the agent is no longer expected back
        ("parado": stopped on purpose, turned off, given up on the memory): withdraws the alert. True when there is
        nothing more to do (withdrawn, gone, no Planou, or a day of failures); 'answered' when the person had already
        answered it (Ciente: 409); False to try on the next pass."""
        code = told.get('code')
        if not code: return True
        from watch_core import planou as pl
        try:
            pl.configure_agent(name, instance_root(name))
            if pl.cancel_ask(code, reason):
                why = 'a sessao voltou' if reason == 'voltou' else 'o agente foi parado ou desligado'
                log(f'{name}: {why}; alerta {code} retirado')
            return True
        except pl.PlanouError as e:
            if e.status == 409: return 'answered'                # the person clicked Ciente
            if e.status in (401, 403, 404): return True          # gone, or a key that no longer opens it
            return now - (told.get('at') or 0) > 86400

    def moved_away(self, found):
        """PLN1215: stops, once per move, the runner of an employee of this machine that Planou moved to another computer
        (see the module's docstring). Only the explicit "moved" counts (data/planou-moved.json); a data/planou-moved.json written on
        another host came in an export package: ignored and removed. Never raises: a stop that failed is logged and
        tried on the next pass."""
        done = self.state.get('moved_stopped') if isinstance(self.state.get('moved_stopped'), dict) else {}
        self.state.pop('adopted_here', None)
        here = socket.gethostname()
        gone = {}
        for name, (_, r) in found.items():
            path = os.path.join(instance_root(name), 'data', 'planou-moved.json')
            if not (r and r['arg']) or not NAME_RE.fullmatch(name) or not os.path.exists(path): continue
            m = read_json(path, {})
            m = m if isinstance(m, dict) else {}
            host = m.get('host')
            if isinstance(host, str) and host.strip() and host.strip().lower() != here.lower():
                try:
                    os.remove(path)
                    log(f'aviso: {name}: data/planou-moved.json de outro computador ({one_line(host, 80)}), veio num pacote; '
                        f'ignorado e apagado')
                except OSError as e:
                    log(f'aviso: {name}: data/planou-moved.json de outro computador nao apagado ({e.__class__.__name__}); ignorado')
                continue
            gone[name] = str(m.get('at') or 'moved')
        for name, why in gone.items():
            if done.get(name) == why: continue
            try:
                stop_adopted(found[name][1], name)
            except (Fail, OSError, subprocess.SubprocessError) as e:
                log(f'aviso: {name}: mudou de computador e o runner nao parou ({one_line(e, 120)}); tento de novo')
                continue
            done[name] = why
            log(f'{name}: mudou de computador (o Planou disse ao agente); runner parado aqui')
        self.state['moved_stopped'] = {n: w for n, w in done.items() if n in gone}

    def adopted(self, a, agent, r):
        """Ligar e Desligar for an agent that already ran here: agents.json "enabled" and the runner, nothing else. Its
        instance is never created, changed nor removed (there is no `remove` for it)."""
        name, desired, status = a['name'], a.get('desired'), a.get('status')
        if desired == 'paused':
            # once: a runner the person starts by hand afterwards (`team <name>`) is theirs
            if status == 'paused': return
            stop_adopted(r, name)
            set_agent_entry(self.cfg['agents_file'], name, False)
            return self.report(a, 'paused')
        if desired != 'run': return
        # only after Desligar (or a failed step): an agent the person runs by hand, off the team list, is left as it is
        turned_on = status in ('paused', 'error') and not agent['enabled'] and set_agent_entry(self.cfg['agents_file'], name, True)
        if r and pid_alive(r['pid'], r['arg']): return self.report(a, 'runner_up')
        if turned_on or status in ('paused', 'error'): return self.report(a, 'terminal_open')
        if status == 'terminal_open' and agent['enabled']: self.no_session(a, adopted=True)

    def fail(self, a, msg):
        st = self.state.setdefault(str(a['agent_id']), {})
        st['failed_at'] = int(time.time())
        st['failed_prefix'] = (a.get('key') or {}).get('prefix')
        try: self.report(a, 'error', msg)
        except ApiError as e: log(f'{a.get("name")}: erro ao informar o estado ({e})')

    def handle(self, a):
        name, desired, status = str(a.get('name') or ''), a.get('desired'), a.get('status')
        key = a.get('key') or {}
        if not NAME_RE.fullmatch(name): raise Fail(f'nome invalido para esta maquina: {name!r}')
        if desired == 'remove': return self.remove(a)
        if desired == 'paused':
            if status in ('terminal_open', 'runner_up', 'validated'): self.pause(a)
            return
        if desired != 'run': return
        if status == 'error':
            st = self.state.get(str(a['agent_id'])) or {}
            new_key = key.get('state') == 'waiting' and key.get('prefix') != st.get('failed_prefix')
            if not new_key and since(st.get('failed_at')) < self.cfg['retry_s']: return
            if key.get('state') != 'waiting' and not (ours(name, a['agent_id']) and os.path.isfile(key_file(name))):
                return                                   # nothing new to try with: wait for a new key
            return self.create(a)
        if status in ('requested', 'creating', 'validated'):
            return self.create(a)
        if key.get('state') == 'waiting' and ours(name, a['agent_id']):
            self.take_key(a)                             # a new key for a running agent: written over the old one
        elif status in ('paused', 'terminal_open', 'runner_up') and ours(name, a['agent_id']) and os.path.isfile(key_file(name)):
            self.vault_key(a)                            # PLN1253: an instance made before the vault, or a retry
        if status == 'paused':
            set_agent_entry(self.cfg['agents_file'], name, True)
            return self.report(a, 'terminal_open', None if a.get('mode') == 'live' else TEST_MODE)
        if name in self.moving: return              # PLN1386: its runner stays stopped while the package goes
        if status in ('terminal_open', 'runner_up') and self.after_reboot(a, status): return
        if status == 'terminal_open':
            return self.report(a, 'runner_up') if runner_alive(name) else self.no_session(a)

    def take_key(self, a):
        r = self.api.pick_up_key(a['agent_id'])
        key = r.get('key') if isinstance(r, dict) else None
        if not isinstance(key, str) or not key.startswith('pl_ag_') or any(c.isspace() for c in key):
            raise Fail('o Planou devolveu uma chave em formato inesperado')
        write_key(a['name'], key)
        m = marker(a['name']) or {}
        m['key_prefix'] = r.get('key_prefix'); m['key_written_at'] = datetime.now().isoformat(timespec='seconds')
        write_atomic(os.path.join(instance_root(a['name']), 'data', MARKER), json.dumps(m, indent=1) + '\n', 0o600)
        log(f'{a["name"]}: chave retirada e gravada em {key_file(a["name"])} (0600)')
        self.vault_key(a)

    def vault_key(self, a):
        """PLN1253: the instance's vault key pair (secrets/cofre.key, made here, never replaced) and its public key
        registered on Planou with the agent's own key (scope vault:key, which only the key handed here carries). Once
        per agent key: done, refused (403: a key without the scope) or a fingerprint that differs waits for a new key;
        a network failure or a missing libsodium is tried again after retry_s. First, libsodium for the Pythons that
        use the vault (ensure_sodium); while one of them has none, the note goes to Planou and is tried again after
        retry_s. Never fails the pass."""
        name = a['name']
        try:
            from watch_core import vault
            key = read_agent_key(name)
            if not key: return
            tag = hashlib.sha256(key.encode()).hexdigest()[:12]      # which agent key it was, never the key
            m = marker(name) or {}
            v = m.get('vault') if isinstance(m.get('vault'), dict) else {}
            done = v.get('key') == tag and bool(v.get('fingerprint') or v.get('refused'))
            if done and not v.get('note'): return
            if v.get('key') == tag and since(v.get('at')) < self.cfg['retry_s']: return
            rec = {k: v[k] for k in ('fingerprint', 'refused') if done and k in v}
            rec.update(key=tag, at=int(time.time()))
            bad = [(py, st, why) for py, st, why in ensure_sodium() if st not in ('ok', 'installed')]
            if bad:
                rec['note'] = ('cofre: sem libsodium neste computador e sem o pip do python3; instale python3-pip ou '
                               'libsodium23 e o provisionador tenta de novo' if any(st == 'no_pip' for _p, st, _w in bad)
                               else f'cofre: o PyNaCl fixado nao instalou ({one_line(bad[0][2], 120)})')
                if v.get('note') != rec['note']:
                    log(f'{name}: {rec["note"]} ({", ".join(py for py, _s, _w in bad)})')
            own_ok = not any(py == sys.executable for py, _s, _w in bad)
            if not done and not own_ok:
                rec['error'] = 'sodium'
            elif not done:
                self.register_vault_key(a, client_key=key, rec=rec, v=v)
            m['vault'] = rec
            write_atomic(os.path.join(instance_root(name), 'data', MARKER), json.dumps(m, indent=1) + '\n', 0o600)
            if rec.get('note') != v.get('note') and a.get('status') in VAULT_NOTE_STATUSES:
                self.report(a, a['status'], base_detail(a.get('detail')))   # the note on (or off) the employee's page
        except Exception as e:                           # the vault never stops the provisioner
            log(f'{name}: chave do cofre: {type(e).__name__}: {one_line(str(e), 200)}')

    def register_vault_key(self, a, client_key, rec, v):
        from watch_core import vault
        name = a['name']
        try:
            client = vault.Client(self.api.base, client_key, opener=self.api._open, user_agent=USER_AGENT,
                                  timeout=self.api.timeout)
            res = vault.register(instance_root(name), client, socket.gethostname()[:255])
            if res['matches']:
                rec['fingerprint'] = res['local_fingerprint']
                changed = f'; chave nova, {res.get("grants_removed") or 0} acesso(s) removido(s)' if res.get('changed') else ''
                log(f'{name}: chave do cofre registrada no Planou, impressao digital {res["local_fingerprint"]}{changed}')
                link_cofre()
            else:
                rec['refused'] = 'fingerprint'
                log(f'{name}: chave do cofre com impressao digital diferente no Planou ({res.get("fingerprint")} x '
                    f'{res["local_fingerprint"]}); nao use o cofre')
        except vault.VaultError as e:
            if e.status in (400, 403, 404, 422):
                rec['refused'] = e.code
                log(f'{name}: o Planou recusou a chave do cofre ({e.status} {e.code})' +
                    ('; esta chave do agente nao tem o escopo vault:key (Gerar chave nova na tela Time)'
                     if e.code == 'forbidden_scope' else ''))
            else:
                rec['error'] = e.code
                if v.get('error') != e.code: log(f'{name}: chave do cofre nao registrada ({e.message}); tento de novo')
        except vault.SodiumMissing as e:
            rec['error'] = 'sodium'
            if v.get('error') != 'sodium': log(f'{name}: cofre: {e}')

    def create(self, a):
        name, aid, key = a['name'], str(a['agent_id']), a.get('key') or {}
        mine = ours(name, aid)
        if not mine:
            why = name_in_use(name, self.cfg['agents_file'])
            if why: raise Fail(why + '; escolha outro nome ou remova o antigo')
            check_agents_file(self.cfg['agents_file'])  # a missing or broken agents.json stops here, before anything is made
            # rendered before `creating`: a request that cannot be made (unknown role) is one `error`, retried quietly
            cfg, instr = render(a, self.cfg['template'])
        self.report(a, 'creating')
        root = instance_root(name)
        if not mine:
            # the workspace side first (it may fail on an unmounted drive), then the marker, then the links: config.json
            # and instructions.md are written through the config/ link (PLN0410)
            links = prepare_workspace(name, cfg, a.get('work_dir'))
            os.makedirs(os.path.join(root, 'data'), exist_ok=True)
            write_atomic(os.path.join(root, 'data', MARKER), json.dumps(
                {'agent_id': aid, 'name': name, 'mode': a.get('mode'),
                 'created_at': datetime.now().isoformat(timespec='seconds')}, indent=1) + '\n', 0o600)
            link_workspace(name, links)
            write_atomic(os.path.join(root, 'config', 'config.json'),
                         json.dumps(cfg, ensure_ascii=False, indent=2) + '\n', 0o644)
            write_atomic(os.path.join(root, 'config', 'instructions.md'), instr, 0o644)
            log(f'{name}: instancia criada em {root} ({"ligada" if cfg["live"] else "modo teste"})')
        run_validate(name)
        if key.get('state') == 'waiting':
            self.take_key(a)
        elif os.path.isfile(key_file(name)):
            self.vault_key(a)
        else:
            raise Fail({'expired': 'a chave expirou no cofre; gere outra na tela Time',
                        'picked_up': 'a chave ja foi retirada e nao esta nesta maquina; gere outra na tela Time'}
                       .get(key.get('state'), 'o funcionario nao tem chave no cofre; gere uma na tela Time'))
        self.report(a, 'validated')
        snapshot(self.cfg)
        set_agent_entry(self.cfg['agents_file'], name, True,
                        {'cwd': a.get('work_dir') or '~', 'skill': f'agent {name}', 'rotate': True})
        for line in planou_on_lines(self.cfg['base_url']): log(f'{name}: {line}')
        self.state.pop(aid, None)
        self.report(a, 'terminal_open', None if a.get('mode') == 'live' else TEST_MODE)

    def pause(self, a):
        stop_runner(self.cfg, a['name'])
        close_session(a['name'])
        set_agent_entry(self.cfg['agents_file'], a['name'], False)
        self.report(a, 'paused')

    def remove(self, a):
        name, aid, root = a['name'], str(a['agent_id']), instance_root(a['name'])
        if os.path.lexists(root) and not ours(name, aid):
            raise Fail(f'{root} nao foi criada pelo provisionador para este funcionario; remova a mao')
        if os.path.lexists(root):
            stop_runner(self.cfg, name)
            close_session(name, 'removido pelo Planou')
        if ours(name, aid):
            set_agent_entry(self.cfg['agents_file'], name, None)
        if os.path.lexists(root):
            shutil.rmtree(os.path.join(root, 'secrets'), ignore_errors=True)
            dest = prov_dir('removed', f'{name}-{datetime.now().strftime("%Y%m%d%H%M%S")}')
            os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
            shutil.move(root, dest)
            sess = os.path.join(team_dir(), name + '.session')
            if os.path.isfile(sess): shutil.move(sess, os.path.join(dest, name + '.session'))
            log(f'{name}: instancia arquivada em {dest} (sem os segredos)')
        self.state.pop(aid, None)
        self.report(a, 'removed')


TEST_MODE = 'modo teste: o runner so sobe com "live": true no config.json'
WINDOW_OPEN_NO_LOGIN = 'A janela do funcionário está aberta e ainda não entrou: confira o login do Claude Code nela'
NO_SESSION = 'nenhuma sessao subiu: abra o funcionario num terminal do computador com: {run}'
FALLBACK_UP = 'sem VS Code: subi a sessao pelo terminal (tmux). Para ver: {see}'
FALLBACK_NO_RUNNER = ('subi a sessao pelo terminal (tmux), mas o runner nao subiu: veja o que ela espera com {see}, '
                      'ou abra o funcionario num terminal do computador com: {run}')


# ---------------------------------------------------------------- update without git (PLN0297)

INSTALL_MARK = '.planou-install'
UPDATE_STATE = 'update.json'


def install_root():
    """The installer's archive copy holding the plugin in use (<root>/plugins/agent with <root>/.planou-install and no
    .git), or None. A git clone is handled by git_clone_root (PLN0352)."""
    from watch_core import self_update as su
    return su.archive_root(live_dir())


# ---------------------------------------------------------------- the installer's git clone (PLN0352)
# The rule lives in watch_core/self_update.py (PLN0353): the runner's heartbeat reports the same answer to Planou.

GIT_REPO = 'https://github.com/davibauer/planou-agent.git'   # the only origin a clone may follow (tests patch it)
GIT_BRANCH = 'main'
GIT_TIMEOUT_S = 120

# The log words of each reason of watch_core.self_update.git_skip.
GIT_SKIP_TEXT = {
    'development': 'nao e a pasta do instalador',
    'no_git': 'git nao encontrado',
    'not_own_repo': 'a pasta nao e um repositorio git proprio',
    'other_remote': 'o remote origin nao e davibauer/planou-agent',
    'other_branch': f'fora da branch {GIT_BRANCH}',
    'local_changes': 'tem mudanca local em arquivo rastreado',
    'local_commits': 'tem commit local que o origin nao tem',
    'untracked_conflict': 'tem arquivo nao rastreado no lugar de um que a versao nova traz',
}


def repo_key(url):
    from watch_core import self_update as su
    return su.repo_key(url)


def git_clone_root():
    """The git checkout that holds the plugin in use (the folder two levels above it, with a .git), or None."""
    from watch_core import self_update as su
    return su.clone_root(live_dir())


def git(root, *args, timeout=None):
    """`git -C root args` (watch_core.self_update.git); a missing git or a timeout becomes Fail, so the service loop
    goes on. A timeout stops git's whole process group, the git-remote-https of a fetch included (PLN0351); None is
    GIT_TIMEOUT_S read now."""
    from watch_core import self_update as su
    try:
        return su.git(root, *args, timeout=GIT_TIMEOUT_S if timeout is None else timeout)
    except su.GitError as e:
        raise Fail(str(e))


def git_skip_code(root):
    """Why the git clone `root` is not updated here (a code of watch_core.self_update.REASONS), or None when it may be:
    the shared rule of watch_core.self_update.git_skip, against GIT_REPO read now."""
    from watch_core import self_update as su
    try:
        return su.git_skip(root, repo=GIT_REPO)
    except su.GitError as e:
        raise Fail(str(e))


def git_skip_reason(root):
    """git_skip_code in the log words."""
    code = git_skip_code(root)
    return GIT_SKIP_TEXT.get(code, code) if code else None


def git_update(root, tag):
    """Fast-forward of the clone to the release tag (never the tip of main, never a rewrite): fetch main and the tags
    of origin, check the tag is on origin's main (PLN0351: a tag on a side branch is refused even when it would
    fast-forward), then merge --ff-only the tag. A failure leaves the clone as it was (git refuses before touching it)."""
    code, out = git(root, 'fetch', '-q', '--tags', 'origin', f'+refs/heads/{GIT_BRANCH}:refs/remotes/origin/{GIT_BRANCH}')
    if code != 0: raise Fail(f'git fetch --tags origin falhou ({one_line(out, 120)}); nada foi trocado')
    code, sha = git(root, 'rev-parse', '-q', '--verify', f'refs/tags/{tag}^{{commit}}')
    if code != 0: raise Fail(f'a tag {tag} nao esta no origin; nada foi trocado')
    code, out = git(root, 'merge-base', '--is-ancestor', sha, f'refs/remotes/origin/{GIT_BRANCH}')
    if code == 1: raise Fail(f'a tag {tag} nao esta na {GIT_BRANCH} do origin; nada foi trocado')
    if code != 0: raise Fail(f'nao consegui conferir a tag {tag} na {GIT_BRANCH} do origin ({one_line(out, 120)}); nada foi trocado')
    code, out = git(root, 'merge', '-q', '--ff-only', f'refs/tags/{tag}')
    if code != 0: raise Fail(f'a copia nao avanca ate {tag} sem reescrever ({one_line(out, 120)}); nada foi trocado')
    return sha


def latest_release(base, timeout=30):
    """The tag (vX.Y.Z) of the latest release, from where <base>/latest redirects (no GitHub API: no rate limit)."""
    req = urllib.request.Request(base.rstrip('/') + '/latest', headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        final = r.geturl()
    tag = final.rstrip('/').rsplit('/', 1)[-1]
    return tag if re.fullmatch(r'v\d+\.\d+\.\d+', tag) else None


def fetch(url, dest, timeout=120):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, 'wb') as f:
        shutil.copyfileobj(r, f)


def unpack(archive, dest):
    """The archive's files under its single top folder go to `dest`. Only plain files and folders, with relative paths
    that stay inside: anything else (a link, an absolute path, a ..) refuses the whole archive."""
    import tarfile
    with tarfile.open(archive, 'r:gz') as t:
        members = []
        for m in t.getmembers():
            parts = m.name.split('/', 1)
            if len(parts) < 2 or not parts[1].strip('/'): continue
            rel = parts[1]
            if (not (m.isfile() or m.isdir()) or rel.startswith('/') or '..' in rel.split('/')):
                raise Fail(f'arquivo da versao nova com um caminho recusado ({one_line(m.name, 80)})')
            m.name = rel
            members.append(m)
        for m in members:
            target = os.path.join(dest, m.name)
            if m.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with t.extractfile(m) as src, open(target, 'wb') as out:
                shutil.copyfileobj(src, out)
            os.chmod(target, 0o755 if m.mode & 0o111 else 0o644)


# ---------------------------------------------------------------- update held back (PLN0452)
# 20/10 to 02/11/2026 the installer's clone had a changed tracked file and no new version reached the agents for 13
# days: the reason was only in this log and in the heartbeat. Now, held back for STUCK_ALERT_AFTER_S with a newer
# release out, one Planou alert (medium), again at most every STUCK_REPEAT_S, and a low one when it moves again.

STUCK_ALERT_AFTER_S = 24 * 3600
STUCK_REPEAT_S = 24 * 3600
STUCK_FILES_MAX = 5
STUCK_HINT = {
    'local_changes': 'veja a mudanca com `git -C {copy} diff` e desfaca (`git -C {copy} checkout -- <arquivo>`) ou '
                     'guarde (`git -C {copy} stash`)',
    'local_commits': 'leve o commit local para outro lugar e volte a copia para a main do origin '
                     '(`git -C {copy} log origin/main..HEAD` mostra qual e)',
    'other_branch': 'volte a copia para a main (`git -C {copy} switch main`)',
    'other_remote': 'aponte o origin para o davibauer/planou-agent (`git -C {copy} remote -v` mostra o atual)',
    'untracked_conflict': 'tire o arquivo nao rastreado do caminho (a versao nova traz um com o mesmo nome)',
    'not_own_repo': 'a pasta precisa ser o repositorio do plugin, nao uma subpasta de outro',
    'no_git': 'instale o git ou reinstale pelo instalador por arquivo',
}


def short_path(p):
    home = os.path.expanduser('~')
    return '~' + p[len(home):] if p == home or p.startswith(home + os.sep) else p


def short_text(text):
    """`text` (a reason, often git's own output) with the home folder written as ~, as short_path does to a path."""
    home = os.path.expanduser('~').rstrip(os.sep)
    if not home: return text
    # the home itself as a whole path: not inside another path (/mnt/backup/home/u, /var/root) nor a longer name (/home/u2)
    return re.sub(r'(?<![\w.~/-])' + re.escape(home) + r'(?![\w.-])', '~', text)


def held_files(root, code):
    """The repo-relative files behind a git_skip code (at most STUCK_FILES_MAX), [] when it names none or git fails."""
    from watch_core import self_update as su
    try:
        if code == 'local_changes':
            c, out = su.git(root, 'diff', '--name-only', 'HEAD', timeout=30)
        elif code == 'local_commits':
            c, out = su.git(root, 'log', '--name-only', '--format=', 'HEAD', '--not', '--remotes=origin', timeout=30)
        elif code == 'untracked_conflict':
            c, out = su.git(root, 'ls-files', '--others', '--exclude-standard', timeout=30)
            c2, tree = su.git(root, 'ls-tree', '-r', '--name-only', f'refs/remotes/origin/{GIT_BRANCH}', timeout=30)
            if c2 != 0: return []
            out = '\n'.join(sorted(set(out.splitlines()) & set(tree.splitlines())))
        else:
            return []
    except su.GitError:
        return []
    if c != 0: return []
    seen = []
    for f in out.splitlines():
        f = f.strip()
        if f and f not in seen: seen.append(f)
    return seen[:STUCK_FILES_MAX]


def alert_agents(names):
    """The instances that may send the update alert, in the order tried: `planou` first, then the ones this
    provisioner created, then the others alphabetically. Never a work-watch-* (a company's agent) and never one whose
    confidentiality in force is "minimum": the alert would go out under a company's identity and land in its cache."""
    from watch_core import planou as pl
    names = sorted(n for n in names if not n.startswith('work-watch'))
    names.sort(key=lambda n: (n != 'planou', not isinstance(marker(n), dict)))
    out = []
    for n in names:
        try:
            pc = pl.agent_settings(instance_root(n), n) or {}
        except Exception:
            continue
        if pl.in_effect(instance_root(n), pc.get('confidentiality') or 'title') == 'minimum': continue
        out.append(n)
    return out


def send_update_alert(title, severity, context, ref):
    """One Planou alert about the update, through watch_core.planou.raise_alert under the key of an agent of this
    computer (the provisioner's own credential has no /asks), chosen by alert_agents: the first one whose Planou is on;
    a 401/403 tries the next one. True when Planou took it; False (tried again on the next round) when no instance can
    send or Planou did not answer. Never raises: a failure here must not stop the update nor the provisioner.
    configure_agent leaves watch_core.planou's global state (_S) on that agent; nothing else the provisioner uses
    (self_update, rollout, team_agents) calls watch_core.planou today, so it contaminates nothing; keep it that way: the
    only other caller, the stale session alert (PLN1367), also calls configure_agent right before each call."""
    try:
        from watch_core import planou as pl
        try:
            names = [n for n in os.listdir(agent_base()) if os.path.isfile(key_file(n))]
        except OSError:
            names = []
        for n in alert_agents(names):
            try:
                pl.configure_agent(n, instance_root(n))
                if not pl.active(): continue
                pl.raise_alert(title[:300], 'plugin_update', severity, context[:4000], None, ref)
                return True
            except pl.PlanouError as e:
                if e.status in (401, 403): continue          # a revoked key: the next agent may still send
                log(f'aviso: alerta da atualizacao fica para a proxima volta (Planou: {one_line(e.message, 120)})')
                return False
            except (OSError, ValueError):
                continue
    except Exception as e:                                   # never the message: it may carry what was sent
        log(f'aviso: alerta da atualizacao fica para a proxima volta (erro {type(e).__name__})')
        return False
    log('aviso: alerta da atualizacao fica para a proxima volta (nenhum agente deste computador pode mandar)')
    return False


def update_held(st, now, reason, code, files, copy, disk, latest):
    """The update did not happen for `reason` (git_skip of the clone, or a refused swap). Keeps since when it started
    (a new reason keeps the start) and, with a newer release `latest` than `disk` and STUCK_ALERT_AFTER_S gone, sends
    the medium alert, again at most every STUCK_REPEAT_S. Without a newer release nothing is held back: no alert, and
    the "voltou" one when an alert went out. Changes st; the caller writes it."""
    from watch_core import rollout as ro
    reason = short_text(reason)
    s = st.get('stuck') if isinstance(st.get('stuck'), dict) else {}
    s.setdefault('since', int(now))
    s.update(reason=reason, files=list(files or []))
    st['stuck'] = s
    if now - float(s['since']) < STUCK_ALERT_AFTER_S: return
    if not latest or not disk or ro.vkey(latest) <= ro.vkey(disk):
        if s.get('alerted_at') and update_back(st, now, disk): st['stuck'] = {'since': s['since'], 'reason': reason,
                                                                              'files': s['files']}
        return
    s.update(version=disk, available=latest)
    if s.get('alerted_at') and now - float(s['alerted_at']) < STUCK_REPEAT_S: return
    days = int((now - float(s['since'])) // 86400)
    title = (f'Atualizacao do plugin agent parada ha {days} dia{"s" if days != 1 else ""} em {computer_name()}: '
             f'{disk} em uso, {latest} disponivel')
    hint = STUCK_HINT.get(code)
    ctx = '\n'.join([
        f'Motivo: {reason}.',
        'Arquivo: ' + (', '.join(s['files']) if s['files'] else 'nenhum arquivo especifico') + '.',
        f'Copia: {copy}.',
        f'Versao em uso: {disk}; disponivel: {latest}. Nenhum agente deste computador recebe versao nova enquanto isso durar.',
        (f'Para destravar: {hint.format(copy=copy)}. ' if hint else '') +
        'O provisionador avanca sozinho na volta seguinte (ate 30 min) e avisa quando voltar.'])
    ref = f'plugin-update-stuck-{s["since"]}-{time.strftime("%Y-%m-%d", time.localtime(now))}'
    if send_update_alert(title, 'medium', ctx, ref):
        s['alerted_at'], s['alerts'] = int(now), int(s.get('alerts') or 0) + 1
        log(f'atualizacao parada ha {days} dia(s) ({reason}): alerta mandado ao Planou')


def update_back(st, now, disk):
    """The update moves again (done, or nothing newer to bring): the low "voltou" alert when the medium one went out
    for this stretch. True when nothing more is owed (st['stuck'] may go); False keeps it for the next round."""
    s = st.get('stuck') if isinstance(st.get('stuck'), dict) else None
    if not s or not s.get('alerted_at'): return True
    title = f'Atualizacao do plugin agent voltou em {computer_name()}: {disk} em uso'
    ctx = (f'A copia do instalador estava parada desde {time.strftime("%d/%m %H:%M", time.localtime(float(s["since"])))} '
           f'({s.get("reason")}). Agora esta em {disk} e segue a versao publicada sozinha. Nada a fazer.')
    if not send_update_alert(title, 'low', ctx, f'plugin-update-back-{s["since"]}'): return False
    log('atualizacao voltou a andar: alerta baixo mandado ao Planou')
    return True


def update_ok(st, now, disk):
    """Nothing held back any more: st['stuck'] goes once the "voltou" alert (if owed) went out."""
    if 'stuck' in st and update_back(st, now, disk): st.pop('stuck', None)


def auto_update(cfg, now=None, force=False):
    """Brings the installer's copy to the latest release when it is newer (see the docstring at the top): the archive
    copy by the release's .tar.gz, the installer's git clone by a fast-forward to the release tag (PLN0352). Returns
    the new version, or None. Reads the release at most every update_every_s; a failure is logged and tried on the
    next round. Another git copy (development) is never touched: one log line per reason. PLN0452: held back for a
    day with a newer release out, Planou gets an alert (update_held)."""
    from watch_core import self_update as su
    copy = su.kind(live_dir(), cfg.get('auto_update'))       # the same rule the heartbeat reports (PLN0353)
    if copy in ('disabled', 'development'): return None
    root = install_root() if copy == 'archive' else None
    clone = git_clone_root() if copy == 'clone' else None
    from watch_core import rollout as ro
    now = time.time() if now is None else now
    path = prov_dir('data', UPDATE_STATE)
    st = read_json(path, {})
    if not isinstance(st, dict): st = {}
    if not force and now - float(st.get('checked_at') or 0) < int(cfg['update_every_s']): return None
    st['checked_at'] = int(now)
    base = str(cfg['releases_url']).rstrip('/')
    _plugin, disk = ro.plugin_info(live_dir())
    if clone:
        code = git_skip_code(clone)
        why = GIT_SKIP_TEXT.get(code, code) if code else None
        said = st.get('git_skip')
        if why:
            st['git_skip'] = why
            if said != why: log(f'atualizacao sozinha: copia git em {clone} fica como esta ({why})')
            stuck = st.get('stuck') if isinstance(st.get('stuck'), dict) else {}
            latest = None
            if now - float(stuck.get('since') or now) >= STUCK_ALERT_AFTER_S:
                # only a day into it: the release is read to know whether something newer is held back
                try:
                    tag = latest_release(base)
                    latest = tag[1:] if tag else None
                except (urllib.error.URLError, OSError, ValueError):
                    write_atomic(path, json.dumps(st))
                    return None                      # unknown is not "nothing newer": the state stays as it was
            update_held(st, now, why, code, held_files(clone, code), short_path(clone), disk, latest)
            write_atomic(path, json.dumps(st))
            return None
        st.pop('git_skip', None)
    write_atomic(path, json.dumps(st))
    tag = latest_release(base)
    if not tag or not disk or ro.vkey(tag[1:]) <= ro.vkey(disk):
        if 'stuck' in st:
            update_ok(st, now, disk)
            write_atomic(path, json.dumps(st))
        return None
    try:
        new = update_clone(clone, tag, disk) if clone else update_archive(root, base, tag)
    except Fail as e:
        update_held(st, now, one_line(str(e), 200), None, [], short_path(clone or root), disk, tag[1:])
        write_atomic(path, json.dumps(st))
        raise
    # the record of the update first: the "voltou" alert after it can never lose it
    st['updated'] = dict({'from': disk, 'to': tag[1:], 'at': int(now)}, **({'how': 'git'} if clone else {}))
    write_atomic(path, json.dumps(st))
    log(f'plugin agent atualizado sozinho: {disk} -> {tag[1:]} ' +
        (f'(copia git, fast-forward ate a tag {tag}, {new[:12]})' if clone else '(arquivo da versao conferido pelo SHA-256)'))
    if 'stuck' in st:
        update_ok(st, now, tag[1:])
        write_atomic(path, json.dumps(st))
    return tag[1:]


def update_clone(clone, tag, disk):
    """The fast-forward of the installer's clone to `tag`; the commit, or Fail."""
    from watch_core import rollout as ro
    sha = git_update(clone, tag)
    _plugin, now_disk = ro.plugin_info(live_dir())
    if now_disk != tag[1:]:
        raise Fail(f'a copia git foi para {tag} mas o plugin.json diz {now_disk}')
    return sha


def update_archive(root, base, tag):
    """The archive copy swapped for the release `tag`, checked by its .sha256; Fail leaves the copy as it was."""
    url = f'{base}/download/{tag}/planou-agent-{tag}.tar.gz'
    work = tempfile.mkdtemp(prefix='.planou-update.', dir=os.path.dirname(root))
    try:
        archive = os.path.join(work, 'plugin.tar.gz')
        fetch(url, archive)
        fetch(url + '.sha256', archive + '.sha256')
        with open(archive + '.sha256') as f: want = (f.read().split() or [''])[0].lower()
        import hashlib
        h = hashlib.sha256()
        with open(archive, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''): h.update(chunk)
        if not re.fullmatch(r'[0-9a-f]{64}', want) or h.hexdigest() != want:
            raise Fail(f'a versao {tag} baixada nao confere com o .sha256 ({h.hexdigest()[:12]}...); nada foi trocado')
        new = os.path.join(work, 'copy')
        os.makedirs(new)
        unpack(archive, new)
        if not os.path.isfile(os.path.join(new, 'plugins', 'agent', 'skills', 'agent', 'scripts', 'provisioner.py')):
            raise Fail(f'a versao {tag} baixada nao tem o plugin agent; nada foi trocado')
        with open(os.path.join(new, INSTALL_MARK), 'w') as f: f.write(url + '\n')
        old = os.path.join(work, 'old')
        os.rename(root, old)
        try:
            os.rename(new, root)
        except OSError:
            os.rename(old, root)
            raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ''


def try_update(cfg):
    try:
        return auto_update(cfg)
    except Fail as e:
        log(f'aviso: atualizacao: {e}')
    except (urllib.error.URLError, OSError, ValueError) as e:
        log(f'aviso: atualizacao: nao consegui ler a versao nova ({e.__class__.__name__})')
    return None


# ---------------------------------------------------------------- CLI

def lock_or_exit():
    os.makedirs(prov_dir(), mode=0o700, exist_ok=True)
    fd = os.open(prov_dir('provisioner.lock'), os.O_RDWR | os.O_CREAT, 0o600)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('provisionador: ja tem outro rodando (provisioner.lock)')
    return fd


def make():
    cfg = load_settings()
    return cfg, Planou(cfg['base_url'], load_credential(), cfg['timeout_s'])


# ---------------------------------------------------------------- self-update (rollout) and the unit

EXIT_RESTART = 75           # "restart me": systemd (Restart=always) starts the service again, on the chosen version
ROLLOUT_AGENT = 'agent-provisioner'
UNIT_NAME = 'agent-provisioner.service'
UNIT_MARK = '# Local provisioner of the agent plugin'
BENCH_UNITS = ('agent-bench.service', 'agent-bench.timer')   # PLN1179, installed by maintain_unit
BENCH_MARK = '# Weekly benchmark of the agent plugin'
if SCRIPTS not in sys.path: sys.path.insert(0, SCRIPTS)


def live_dir():
    """The plugin copy in use (the one ~/.claude/skills/agent points at). A pinned provisioner runs from a snapshot in
    ~/.cache/team/plugins and gets the live folder in PROVISIONER_LIVE."""
    from watch_core import rollout as ro
    return os.environ.get('PROVISIONER_LIVE') or ro.plugin_dir(SCRIPTS)


def choose():
    """(plugin, version to run, why) from the copy in use and ~/.config/team/rollout.json, read only (the runners'
    canary writes it): without a canary for the plugin, the version on disk; with one, the version on disk once
    released, else the last released one. (plugin, None, why) when no version may run."""
    from watch_core import rollout as ro
    live = live_dir()
    plugin, disk = ro.plugin_info(live) if live else (None, None)
    if not disk: return plugin, None, 'sem plugin.json na copia em uso'
    data = ro.load()
    if not ro.active(data, plugin) or not ro.versions(data, plugin): return plugin, disk, 'disco'
    target, mode = ro.decide(data, plugin, ROLLOUT_AGENT, disk)
    return plugin, target, mode


WAIT_S = int(os.environ.get('PROVISIONER_WAIT_S') or 300)   # waiting for a version it can run (tests shorten it)
RUNNABLE = ('released', 'canary')


def script_of(snap):
    """provisioner.py inside the plugin copy `snap`, at the place this one has in its own copy (live or snapshot)."""
    from watch_core import rollout as ro
    own = ro.plugin_dir(SCRIPTS)
    return os.path.join(snap, os.path.relpath(os.path.realpath(SCRIPTS), os.path.realpath(own)), 'provisioner.py')


def resolve(current):
    """(plugin, version, why, script) to run: script None when it is this code; version None when none can run now
    (why says why, for the log). PLN0186: a released version older than the provisioner has no provisioner.py, and
    running it was "can't open file", exit 2 and a restart every 5 s. Then the newest newer version released or in
    canary that has the script runs instead (never a refused one, nor one the canary has not seen); none, it waits."""
    from watch_core import rollout as ro
    plugin, target, why = choose()
    if target is None: return plugin, None, f'nenhuma versao liberada de {plugin} ({why})', None
    if target == current: return plugin, target, why, None
    live = live_dir()
    snap = ro.snapshot(live, plugin, target)
    if not snap: return plugin, None, f'sem copia da versao {target} de {plugin}', None
    if os.path.isfile(script_of(snap)): return plugin, target, why, script_of(snap)
    data = ro.load()
    for v in sorted(ro.versions(data, plugin), key=ro.vkey, reverse=True):
        st = ro.state(data, plugin, v)
        if ro.vkey(v) <= ro.vkey(target) or st not in RUNNABLE: continue
        note = f'a {target} ({why}) nao tem o provisionador; {v} {ro.STATES_PT[st]}'
        if v == current: return plugin, v, note, None
        s = ro.snapshot(live, plugin, v)
        if s and os.path.isfile(script_of(s)): return plugin, v, note, script_of(s)
    return plugin, None, (f'a versao {target} de {plugin} ({why}) nao tem o provisionador (scripts/provisioner.py) e '
                          f'nenhuma versao mais nova liberada ou em canario tem'), None


def wait_and_restart(current, why):
    """No version to run: one clear line, then wait (checking every little while whether one can run now) and exit 75
    so systemd starts it again. Never a fast loop under Restart=always."""
    log(f'aviso: {why}; espero ate {WAIT_S} s por uma versao que possa rodar e reinicio (codigo {EXIT_RESTART})')
    step, end = max(1, min(30, WAIT_S // 10)), time.monotonic() + WAIT_S
    while time.monotonic() < end:
        time.sleep(min(step, max(0, end - time.monotonic())))
        try: _p, ver, _w, _s = resolve(current)
        except Exception: continue
        if ver: log(f'versao {ver} pode rodar; reinicio'); break
    sys.exit(EXIT_RESTART)


def pin(argv, current):
    """At start: when the version to run is not this code's, exec the provisioner of a snapshot of it. Returns only
    when this code is the one to run (or no other can be had)."""
    try: plugin, target, why, script = resolve(current)
    except Exception as e:                              # a broken rollout.json never stops the service
        log(f'aviso: rollout ilegivel ({e.__class__.__name__}); sigo na {current}'); return
    if target is None: wait_and_restart(current, why)
    if script is None:
        if 'nao tem o provisionador' in why: log(f'aviso: {why}: sigo na {target}')
        return
    log(f'versao {target} ({why}): rodando a copia {script}')
    os.environ['PROVISIONER_LIVE'] = live_dir()
    os.execv(sys.executable, [sys.executable, script, 'run', *argv])


def kept_exec(have, want):
    """`want` with the ExecStart of `have` when that one runs another copy of the plugin that still exists (a clone of
    development, say): the unit follows the template but never swaps the copy someone chose. Same rule as
    install-provisioner.sh."""
    def exec_line(text):
        return next((ln for ln in text.splitlines() if ln.startswith('ExecStart=')), None)
    h, w = exec_line(have), exec_line(want)
    if not h or not w or h == w: return want
    py = next((t for t in h[len('ExecStart='):].split() if t.endswith('provisioner.py')), None)
    if not py or not os.path.isfile(py.replace('%h', os.path.expanduser('~'))): return want
    return want.replace(w, h, 1)


def maintain_unit():
    """The installed unit follows this version's template: rewritten and daemon-reload when it differs. Only a unit this
    plugin installed (its first line) is touched; an ExecStart that runs another existing copy stays (kept_exec).
    PLN1179: on a computer whose provisioner unit this plugin installed, the weekly benchmark's units
    (agent-bench.service and .timer) are written when missing (and the timer enabled, that once: a person who turns it
    off later keeps it off) and follow the template when this plugin wrote them. The timer spends nothing where the
    bench was never calibrated (bench/trigger.py)."""
    unit_dir = os.path.join(os.environ.get('XDG_CONFIG_HOME') or home('.config'), 'systemd', 'user')
    unit = os.path.join(unit_dir, UNIT_NAME)
    try:
        with open(os.path.join(SKILL_DIR, 'provisioner', UNIT_NAME)) as f: want = f.read()
        with open(unit) as f: have = f.read()
    except OSError:
        return
    if not have.startswith(UNIT_MARK): return
    notes, new_timer = [], False
    want = kept_exec(have, want)
    if have != want:
        write_atomic(unit, want, 0o644)
        notes.append(f'unit atualizada ({unit})')
    for name in BENCH_UNITS:
        try:
            with open(os.path.join(SKILL_DIR, 'provisioner', name)) as f: bwant = f.read()
        except OSError:
            continue                                    # a copy without the bench
        path = os.path.join(unit_dir, name)
        try:
            with open(path) as f: bhave = f.read()
        except OSError:
            bhave = None
        if bhave == bwant or (bhave is not None and not bhave.startswith(BENCH_MARK)): continue
        write_atomic(path, bwant, 0o644)
        notes.append(f'unit {"gravada" if bhave is None else "atualizada"} ({path})')
        new_timer = new_timer or (bhave is None and name.endswith('.timer'))
    if not notes: return
    ctl = os.environ.get('SYSTEMCTL') or 'systemctl'
    cmds = [['daemon-reload']] + ([['enable', '--now', BENCH_UNITS[1]]] if new_timer else [])
    for c in cmds:
        try:
            r = subprocess.run([ctl, '--user', *c], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
            notes.append(f'{" ".join(c)} ' + ('ok' if r.returncode == 0 else f'saiu com {r.returncode}'))
        except (OSError, subprocess.SubprocessError) as e:
            notes.append(f'{" ".join(c)} falhou ({e.__class__.__name__})')
    log('; '.join(notes))


def cmd_run(argv):
    interval = None
    if argv[:1] == ['--interval'] and len(argv) > 1 and argv[1].isdigit(): interval = int(argv[1])
    # an explicit handler: a SIGTERM inherited as ignored would otherwise keep the service from stopping
    signal.signal(signal.SIGTERM, lambda *_: (log('provisionador parando'), sys.exit(0)))
    from watch_core import rollout as ro
    import team_agents, team_status                     # noqa: F401  loaded now: a git pull later never mixes versions
    plugin, current = ro.plugin_info(ro.plugin_dir(SCRIPTS))
    pin(argv, current)
    try:
        cfg, api = make()
    except SystemExit as e:                             # no credential yet: do not spin under Restart=always
        log(str(e.code)); time.sleep(60); raise
    _lock = lock_or_exit()
    maintain_unit()
    every = interval or int(cfg['interval_s'])
    log(f'provisionador no ar: {plugin} {current}, {cfg["base_url"]}, a cada {every} s')
    last_err, wait, told = None, every, False
    while True:
        try:
            told = told or tell_version(api, current)
            Provisioner(cfg, api).pass_once()
            try_update(cfg)
            if last_err: log('Planou respondeu de novo')
            last_err, wait = None, every
        except ApiError as e:
            msg = ('credencial recusada; gere outra com scripts/connect-provisioner.sh' if e.status == 401 else
                   'o Planou recusou por nao ser local (403 not_local); use a porta local' if e.status == 403 else str(e))
            if msg != last_err: log(f'aviso: {msg}')
            last_err, wait = msg, min(max(wait * 2, every), 300)
        except (urllib.error.URLError, OSError, ValueError) as e:
            msg = f'Planou fora do ar ({e.__class__.__name__})'
            if msg != last_err: log(f'aviso: {msg}')
            last_err, wait = msg, min(max(wait * 2, every), 300)
        # between two passes (never in the middle of a request): a new version to run means exit and be restarted
        try: _p, target, why, _s = resolve(current)
        except Exception: target = current
        if target and target != current:
            log(f'versao nova de {plugin}: {current} -> {target} ({why}); saindo para o systemd reiniciar')
            sys.exit(EXIT_RESTART)
        time.sleep(wait)


def cmd_once(_argv):
    cfg, api = make()
    _lock = lock_or_exit()
    try:
        Provisioner(cfg, api).pass_once()
        try_update(cfg)
    except ApiError as e:
        raise SystemExit(f'provisionador: {e}')
    except urllib.error.URLError as e:
        raise SystemExit(f'provisionador: Planou fora do ar ({e.__class__.__name__})')


def cmd_status(_argv):
    cfg, api = make()
    m = Provisioner(cfg, api).machine()
    if m:
        entries, agents = m
        for a in agents:
            r = runner_of(a['name'], cfg, entries)
            run = 'sem runner conhecido' if not r else ('runner de pe' if pid_alive(r['pid'], r['arg']) else 'runner parado')
            print(f'{a["name"]} (maquina): {"ligado" if a["enabled"] else "desligado"}, {run}')
    for a in api.agents():
        name, k = a.get('name'), a.get('key') or {}
        local = ('instancia nossa' if ours(name, a.get('agent_id')) else
                 'pasta de outro' if os.path.lexists(instance_root(name)) else 'sem pasta')
        entry = agent_entry(cfg['agents_file'], name)
        term = 'fora do agents.json' if entry is None else ('ligado' if entry.get('enabled', True) else 'desligado')
        print(f'{name}: desired={a.get("desired")} status={a.get("status")} chave={k.get("state")} '
              f'modo={a.get("mode")} | {local}, {term}, runner {"de pe" if runner_alive(name) else "parado"}')


def cmd_check(_argv):
    cfg, api = make()
    print(f'credencial: ok (0600); base_url: {cfg["base_url"]}')
    try:
        n = len(api.agents())
    except ApiError as e:
        raise SystemExit(f'Planou: {e}')
    except urllib.error.URLError as e:
        raise SystemExit(f'Planou fora do ar ({e.__class__.__name__})')
    print(f'Planou: ok ({n} funcionario(s) pedido(s))')


# ---------------------------------------------------------------- pair: "Conectar este computador" (PLN0196)

PAIR_USAGE = 'uso: provisioner.py pair [<codigo>] [--base-url URL]  (sem o codigo, ele e lido do terminal, oculto, ou da entrada)'


def clean_text(text, limit):
    t = ''.join(ch for ch in ' '.join(str(text).split()) if ch.isprintable())
    return t[:limit].strip()


def computer_name():
    return clean_text(socket.gethostname(), 80) or 'computador'


def computer_os():
    """'Ubuntu 24.04.1 LTS' from /etc/os-release when there is one, else 'Linux 6.8' (at most 40 characters)."""
    try:
        with open('/etc/os-release') as f:
            for line in f:
                if line.startswith('PRETTY_NAME='):
                    v = clean_text(line.split('=', 1)[1].strip().strip('"\''), 40)
                    if v: return v
    except OSError:
        pass
    return clean_text(f'{platform.system()} {platform.release()}', 40) or 'desconhecido'


def env_with_key(path, key):
    """The file's other lines stay; PLANOU_PROVISIONER_KEY is replaced (or added)."""
    lines = []
    try:
        with open(path) as f: lines = f.read().splitlines()
    except OSError:
        pass
    kept = [ln for ln in lines if not ln.strip().startswith('PLANOU_PROVISIONER_KEY=')]
    return '\n'.join(kept + [f'PLANOU_PROVISIONER_KEY={key}']) + '\n'


def post_pair(base_url, code, name, os_name, timeout):
    """POST /provisioner/pair (public: the code is the only proof). Returns (status, body)."""
    # host (PLN1216): the real hostname, raw as the runner sends it; name is what the screen shows (a Planou before
    # PLN1213 ignores the field)
    data = json.dumps({'code': code, 'name': name, 'os': os_name, 'host': socket.gethostname()}).encode()
    req = urllib.request.Request(base_url + '/provisioner/pair', data=data, method='POST')
    req.add_header('Accept', 'application/json')
    req.add_header('User-Agent', USER_AGENT)
    req.add_header('Content-Type', 'application/json')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: body = json.loads(e.read() or b'{}')
        except (ValueError, OSError): body = {}
        return e.code, body if isinstance(body, dict) else {}


def read_pair_code():
    """The code typed by the person, never in the process arguments (PLN0192): a hidden prompt on a terminal, else the first
    line of stdin (the one-line installer pipes it in)."""
    try:
        if sys.stdin.isatty():
            import getpass
            return getpass.getpass('codigo de pareamento (Time > Computadores): ')
        return sys.stdin.readline()
    except (EOFError, KeyboardInterrupt, OSError):
        return ''


def planou_on_lines(base):
    """This computer joined Planou on purpose (pair, or an employee the page asked for): "planou.enabled" and the address
    in the watch-core config when missing (watch_core/planou_on.py, PLN1417), so the employee's runner talks to Planou.
    The loopback address is the server's own provisioner port (127.0.0.1:5068), never the agents' /v1: not written."""
    from watch_core import planou_on
    return planou_on.ensure(None if planou_on.is_loopback(base) else base)


def cmd_pair(argv):
    code, base = None, None
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a == '--base-url' and rest: base = rest.pop(0)
        elif a.startswith('--base-url='): base = a.split('=', 1)[1]
        elif not a.startswith('-') and code is None: code = a
        else: raise SystemExit(PAIR_USAGE)
    if code is not None and not code.strip(): raise SystemExit(PAIR_USAGE)

    # Everything that can fail here fails BEFORE the call: a successful call spends the code.
    cfg_file = prov_dir('config.json')
    cfg = {}
    if os.path.exists(cfg_file):
        cfg = read_json(cfg_file, None)
        if not isinstance(cfg, dict):
            raise SystemExit(f'provisionador: {cfg_file} ilegivel; corrija ou apague antes de conectar')
    base = normalize_base_url(base or cfg.get('base_url') or PUBLIC_BASE_URL)
    problem = base_url_problem(base)
    if problem: raise SystemExit(f'provisionador: --base-url {problem}')
    secrets = prov_dir('secrets')
    key_path = os.path.join(secrets, 'planou.env')
    try:
        os.makedirs(secrets, mode=0o700, exist_ok=True)
        os.chmod(secrets, 0o700)
        write_atomic(os.path.join(secrets, '.pair-check'), '')
        os.unlink(os.path.join(secrets, '.pair-check'))
        if os.path.exists(key_path) and not os.access(key_path, os.W_OK): raise PermissionError(key_path)
    except OSError as e:
        raise SystemExit(f'provisionador: sem como gravar em {secrets} ({e.__class__.__name__}); nada foi enviado')

    if code is None: code = read_pair_code()      # asked only once the disk is known to be fine
    if not code.strip(): raise SystemExit(f'provisionador: nenhum codigo digitado; nada foi enviado\n{PAIR_USAGE}')
    name, os_name = computer_name(), computer_os()
    try:
        status, body = post_pair(base, code.strip(), name, os_name, DEFAULTS['timeout_s'])
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit(f'provisionador: Planou fora do alcance em {base} ({e.__class__.__name__}); '
                         f'o codigo nao foi usado, tente de novo')
    err = (body.get('error') or {}) if isinstance(body.get('error'), dict) else {}
    if status == 400 and err.get('code') == 'invalid_code':
        raise SystemExit('provisionador: codigo invalido, expirado ou ja usado. '
                         'Gere outro em Time > Computadores e rode o pair de novo (ele vale 10 minutos).')
    if status == 429:
        raise SystemExit('provisionador: muitas tentativas deste endereco. Espere um minuto e tente de novo.')
    if status == 404:
        raise SystemExit(f'provisionador: {base} nao tem /provisioner/pair (Planou anterior a v0.50.0, ou base_url errado)')
    key = body.get('key') if status == 200 else None
    if not isinstance(key, str) or not key.startswith('pl_pv_'):
        detail = clean_text(err.get('message') or err.get('code') or 'resposta inesperada', 200)
        raise SystemExit(f'provisionador: o Planou recusou (HTTP {status}: {redact(detail)})')

    write_atomic(key_path, env_with_key(key_path, key), 0o600)
    cfg['base_url'] = base
    write_atomic(cfg_file, json.dumps(cfg, indent=2, ensure_ascii=False) + '\n', 0o600)
    prefix = str(body.get('key_prefix') or '')
    shown = prefix if re.fullmatch(r'pl_pv_[A-Za-z0-9]{1,16}', prefix) else 'pl_pv_'
    print(f'computador "{clean_text(body.get("name") or name, 80)}" ({os_name}) conectado ao Planou.')
    print(f'credencial {shown}... gravada em {key_path} (0600); base_url: {base}')
    for line in planou_on_lines(base): print(line)
    print('se o servico ja roda, reinicie para ler a credencial nova: systemctl --user restart agent-provisioner')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmds = {'run': cmd_run, 'once': cmd_once, 'status': cmd_status, 'check': cmd_check, 'pair': cmd_pair}
    if not argv or argv[0] not in cmds:
        print(__doc__.split('Usage:')[1].rstrip() if argv[:1] in (['-h'], ['--help']) else
              'uso: provisioner.py run [--interval S] | once | status | check | pair [<codigo>] [--base-url URL]')
        sys.exit(0 if argv[:1] in (['-h'], ['--help']) else 2)
    os.umask(0o077)
    cmds[argv[0]](argv[1:])


if __name__ == '__main__':
    main()

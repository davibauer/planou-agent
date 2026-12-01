"""cofre importar (PLN1270): the credentials already spread over this computer go to the inbox of Planou's vault
(PLN1254), sealed for the inbox public key; the person accepts or refuses each one in Time > Credenciais.

Where it looks (only the agent plugin's instances on this computer):
  - <instance>/secrets/*.env of every instance (~/.config/agent/<name>, and the legacy folders the config already knows:
    ~/.config/work-watch/<x>, ~/.config/<name>): each KEY=value is one credential, named KEY (a variable name only;
    a line that is not a clear KEY=value is listed by its number, never its text: see parse_env). Only regular files
    of at most 4 MiB inside the instances' folders are read (read_file: no FIFO, no link out). The planou.env of each
    instance (and PLANOU_AGENT_KEY, or its value, anywhere) is the agent's own key on Planou: listed as ignored, never
    sent.
  - ~/.git-credentials (and ~/.config/git/credentials): one credential per host, named after the host; the user never
    shows. A line counts only as a clear scheme://user[:password]@host (one `@`, no raw `/`, `?` or `#` before it: a
    password not percent-encoded never names an item); any other line is listed by its number. A token in the user
    (`<token>@host`, `<token>:x-oauth-basic@host`) is the value.
  - gh: `gh auth token --hostname H --user U` for each account `gh auth status --json hosts` knows, in the default gh
    config and in each instance's own (the GH_CONFIG_DIR of its "gh" tool). GH_TOKEN and friends are dropped from gh's
    environment, so only what gh keeps is read. hosts.yml is never read by hand.
  - az stays out (its token renews itself): one line says so.

The same value in two places is one item with two places (grouped here, in memory, and joined on Planou by the keyed
digest). Each item: one POST per instance where it was found (`instance` is one per POST), at most 10 files per POST
and 50 places per item (Planou keeps no more).

Never: a value, or any part of one, in the output, a log, an exception or a file. Nothing is deleted on this computer
(deleting after the first use is the next phase).
"""
import json, os, re, shutil, socket, stat, subprocess, time, urllib.parse

from watch_core import config as wc
from watch_core import vault

NAME_MAX = 80
FILES_PER_POST = 10
PLACES_MAX = 50
SHARED_MAX = 20
ENV_VAR_RE = re.compile(r'[A-Z_][A-Z0-9_]{0,63}')
# a .env line: `export ` allowed, the KEY only a variable name (a piece of a base64 or PEM line never is one with
# anything after its `=`; see parse_env), the value up to the end of the line
ENV_LINE_RE = re.compile(rb'(?:export\s+)?([A-Za-z_][A-Za-z0-9_]{0,127})\s*=\s*(.*)')
PEM_BEGIN, PEM_END = b'-----BEGIN ', b'-----END '
BOM = b'\xef\xbb\xbf'                # an editor's UTF-8 mark at the start of a file
UNRECOGNIZED = 'linha nao reconhecida'
READ_MAX = 4 * 1024 * 1024
MISSING = 'nao existe'
INSTANCE_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,60}')
PASSWORD_RE = re.compile(r'pass|senha|pwd', re.I)
OWN_KEY_FILE = 'planou.env'          # the agent's own key on Planou: importing it would hand the importer to itself
OWN_KEY_VAR = 'PLANOU_AGENT_KEY'     # the same key copied to another file (or a value equal to it anywhere)
OWN_KEY_SKIP = 'a chave do agente no Planou fica no computador'
GH_ENV_DROP = ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN', 'GH_HOST')
GH_TIMEOUT_S = 30
RETRY_DEFAULT_S = 60                 # Planou's limit is a fixed window of a minute and its 429 has no Retry-After
RETRY_MAX_S = 120                    # a proxy's Retry-After of hours would hold the command for hours
RETRIES = 5

SENT, MERGED, ACCEPTED, REFUSED, INVALID, NOT_SENT, TO_SEND = (
    'enviado', 'ja estava na caixa', 'aceito antes', 'recusado', 'invalido', 'nao enviado', 'a enviar')


class Stopped(Exception):
    """The import stopped before the end: Planou refused for all items (no inbox, no scope, full) or the network."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def tilde(p):
    h = os.path.expanduser('~')
    return '~' + p[len(h):] if p == h or p.startswith(h + os.sep) else p


class Source:
    """One credential found: where (instance, path), the name to suggest, and the value (bytes, memory only), or why it
    is ignored (`skip`). __repr__ never shows the value."""
    __slots__ = ('instance', 'path', 'name', 'kind', 'env_var', 'value', 'skip', 'shared_with')

    def __init__(self, instance, path, name, kind='token', env_var=None, value=None, skip=None, shared_with=()):
        self.instance, self.path, self.name, self.kind, self.env_var = instance, path, name, kind, env_var
        self.value, self.skip, self.shared_with = value, skip, list(shared_with)

    def __repr__(self):
        return f'Source({self.instance!r}, {self.path!r}, {self.name!r}, skip={self.skip!r})'


class Item:
    """One value: the first source names it; `places` are all the (instance, path, shared_with, label) where it was
    found (label: the name in that place when it differs, for the screen only)."""
    __slots__ = ('name', 'kind', 'env_var', 'value', 'places', 'state', 'note')

    def __init__(self, src):
        self.name, self.kind, self.env_var, self.value = src.name, src.kind, src.env_var, src.value
        self.places, self.state, self.note = [], TO_SEND, ''

    def __repr__(self):
        return f'Item({self.name!r}, places={len(self.places)}, state={self.state!r})'


def clean_name(name):
    """A name Planou takes: one line, 1 to 80 characters, with a letter or a digit."""
    n = re.sub(r'\s+', ' ', ''.join(c for c in str(name) if c.isprintable())).strip()[:NAME_MAX].strip()
    return n if re.search(r'[A-Za-z0-9]', n) else 'Credencial'


def check_value(value):
    """None when the value can go, else why not (never the value)."""
    if not value: return 'vazio'
    if len(value) > vault.INBOX_VALUE_MAX: return 'maior que 64 KiB'
    try: value.decode('utf-8')
    except UnicodeDecodeError: return 'nao e texto UTF-8'
    return None


# ---------------------------------------------------------------- where the instances live

def has_config(root):
    return os.path.isfile(os.path.join(root, 'config', 'config.json')) or os.path.isfile(os.path.join(root, 'config.json'))


def instance_roots():
    """[(name, root)] of the agent plugin's instances on this computer (a folder with a config, as paths.instances(); a
    backup-* folder never), plus the legacy folder of each one and the legacy work-watch instances (a folder once)."""
    out, seen = [], set()

    def add(name, root):
        r = os.path.realpath(root)
        if r in seen or not os.path.isdir(os.path.join(root, 'secrets')): return
        seen.add(r)
        out.append((name, root))

    base = wc.agent_base()
    try: names = sorted(os.listdir(base))
    except OSError: names = []
    for n in names:
        if INSTANCE_RE.fullmatch(n) and not n.startswith('backup') and has_config(os.path.join(base, n)):
            add(n, os.path.join(base, n))
            add(n, wc.legacy_agent_root(n))
    ww = os.path.expanduser('~/.config/work-watch')
    try: legacy = sorted(os.listdir(ww))
    except OSError: legacy = []
    for x in legacy:
        name = wc.WORK_WATCH_PREFIX + x
        if INSTANCE_RE.fullmatch(name) and has_config(os.path.join(ww, x)): add(name, os.path.join(ww, x))
    return out


def instance_config(root):
    for p in (os.path.join(root, 'config', 'config.json'), os.path.join(root, 'config.json')):
        try:
            with open(p) as f:
                c = json.load(f)
            return c if isinstance(c, dict) else {}
        except (OSError, ValueError):
            continue
    return {}


# ---------------------------------------------------------------- the sources

def read_file(path, inside, outside_why):
    """(bytes, None) of a regular file of at most 4 MiB, or (None, why). A link is followed only when its real path
    stays in one of the folders of `inside` (real paths); a FIFO, a device or a folder is never read (O_NONBLOCK and
    S_ISREG: the agent has no terminal to stop a read that hangs). `why` is MISSING when there is no file."""
    try:
        real = os.path.realpath(path)
        if not any((real + os.sep).startswith(d.rstrip(os.sep) + os.sep) for d in inside): return None, outside_why
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_CLOEXEC', 0))
    except FileNotFoundError:
        return None, MISSING
    except OSError as e:
        return None, f'ilegivel ({type(e).__name__})'
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode): return None, 'nao e arquivo comum'
        if st.st_size > READ_MAX: return None, 'maior que 4 MiB'
        chunks, total = [], 0
        while True:
            b = os.read(fd, 1 << 16)
            if not b: break
            total += len(b)
            if total > READ_MAX: return None, 'maior que 4 MiB'
            chunks.append(b)
        return b''.join(chunks), None
    except OSError as e:
        return None, f'ilegivel ({type(e).__name__})'
    finally:
        os.close(fd)


def _no_bom(data):
    """The bytes without an editor's UTF-8 mark at the start (it would make the first KEY or line unclear)."""
    return data[len(BOM):] if data.startswith(BOM) else data


def _closing(text, q):
    """Index of the quote that closes a value in `text` (after the opening one), or -1; a backslash escapes in "..."."""
    i = 0
    while i < len(text):
        c = text[i:i + 1]
        if c == b'\\' and q == b'"': i += 2; continue
        if c == q: return i
        i += 1
    return -1


def parse_env(data):
    """[(line, KEY or None, value bytes or None, why skipped or None)] of a .env, in order of the lines.

    KEY=value lines, `export ` allowed, the KEY a variable name. A value in quotes may run over several lines, up to the
    closing quote (a PEM between quotes is one value). A line that is not a clear KEY=value comes unnamed, as
    (line, None, None, why): it may be a piece of a value, and a base64 or PEM line that ends in `=` or `==` looks like
    `KEY=` or `KEY==`, so a KEY= whose value is empty or only `=` comes unnamed too. Neither the text of such a line nor
    any part of it ever leaves here."""
    out = []
    lines = _no_bom(data).split(b'\n')
    i = 0
    while i < len(lines):
        n, line = i + 1, lines[i].strip()
        i += 1
        if not line or line.startswith(b'#'): continue
        m = ENV_LINE_RE.fullmatch(line)
        if not m:
            out.append((n, None, None, UNRECOGNIZED))
            continue
        key, v = m.group(1).decode('ascii'), m.group(2).strip()
        q = v[:1]
        if q in (b'"', b"'"):
            text, parts = v[1:], []
            j = _closing(text, q)
            while j < 0 and i < len(lines):
                parts.append(text)
                text = lines[i].rstrip(b'\r')
                i += 1
                j = _closing(text, q)
            if j < 0:
                out.append((n, key, None, 'aspas sem fechamento ate o fim do arquivo'))
                break
            after = text[j + 1:].strip()
            if after and not after.startswith(b'#'):
                out.append((n, None, None, UNRECOGNIZED))
                continue
            out.append((n, key, b'\n'.join(parts + [text[:j]]), None))
            continue
        if not v.strip(b'='):
            out.append((n, None, None, 'vazio' if not v else UNRECOGNIZED))
            continue
        if v.startswith(PEM_BEGIN) and PEM_END not in v:
            while i < len(lines) and PEM_END not in lines[i]: i += 1
            i += 1
            out.append((n, key, None, 'valor em varias linhas sem aspas'))
            continue
        out.append((n, key, v, None))
    return out


def _unnamed(n, last):
    return f'linha {n}' if n == last else f'linhas {n} a {last}'


def env_sources(name, root, own=None, inside=None):
    """The sources of each secrets/*.env of an instance. A link is read only when it stays in `inside` (the real paths
    of the instances' folders: an old folder links into the new one). The agent's own key (planou.env, or
    PLANOU_AGENT_KEY anywhere) is ignored and its value goes to `own`, so the same value is ignored anywhere else."""
    out = []
    d = os.path.join(root, 'secrets')
    try: files = sorted(f for f in os.listdir(d) if f.endswith('.env'))
    except OSError: return out
    inside = inside or (os.path.realpath(root),)
    for f in files:
        p = os.path.join(d, f)
        data, why = read_file(p, inside, 'link para fora das instancias')
        if data is None:
            out.append(Source(name, tilde(p), f, skip=why))
            continue
        run = None          # (first, last, why) of the unnamed lines in a row, listed as one
        for n, key, value, skip in parse_env(data) + [(0, '', None, None)]:
            if key is None:
                if run and run[2] == skip: run = (run[0], n, skip)
                else:
                    if run: out.append(Source(name, tilde(p), _unnamed(run[0], run[1]), skip=run[2]))
                    run = (n, n, skip)
                continue
            if run:
                out.append(Source(name, tilde(p), _unnamed(run[0], run[1]), skip=run[2]))
                run = None
            if not n: break
            if f == OWN_KEY_FILE or key == OWN_KEY_VAR:
                if value and own is not None: own.add(value)
                skip = OWN_KEY_SKIP
            kind = 'password' if PASSWORD_RE.search(key) else 'token'
            env = key if ENV_VAR_RE.fullmatch(key) else None
            skip = skip or check_value(value)
            out.append(Source(name, tilde(p), clean_name(key), kind, env, None if skip else value, skip))
        del data
    return out


GIT_URL_RE = re.compile(r'([A-Za-z][A-Za-z0-9+.-]*)://([^@]*)@([^@]*)')
OAUTH_BASIC = 'x-oauth-basic'        # https://<token>:x-oauth-basic@host: the token is the user


def git_credential_line(line):
    """(host, value bytes) of a ~/.git-credentials line, or None when it is not a clear scheme://user[:password]@host.

    git credential-store writes the user and the password percent-encoded; a line edited by hand may carry a raw `@`,
    `/`, `?` or `#` in the password, and urlsplit would then cut the authority there and take a piece of the password
    as the host (the item's NAME). So the line counts only with a single `@` and no `/`, `?` or `#` before it, and the
    host urlsplit finds must be what comes after that `@`. A token in the user (`<token>@host`, or
    `<token>:x-oauth-basic@host`) is the value."""
    m = GIT_URL_RE.fullmatch(line)
    if not m: return None
    userinfo, rest = m.group(2), m.group(3)
    if re.search(r'[/?#]', userinfo): return None
    authority = re.split(r'[/?#]', rest, 1)[0]
    try:
        u = urllib.parse.urlsplit(line)
        if not u.hostname or u.netloc != userinfo + '@' + authority: return None
        host = u.hostname + (f':{u.port}' if u.port else '')
    except ValueError:
        return None
    user, password = urllib.parse.unquote(u.username or ''), urllib.parse.unquote(u.password or '')
    if u.password is None or password.lower() == OAUTH_BASIC: password = user
    return host, password.encode('utf-8')


def git_credential_sources(instances):
    """One per host of ~/.git-credentials (and ~/.config/git/credentials); the user is never kept. A line that is not
    a clear credential (git_credential_line) is listed by its number, never its text."""
    out = []
    xdg = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    home = os.path.realpath(os.path.expanduser('~'))
    for p in (os.path.expanduser('~/.git-credentials'), os.path.join(xdg, 'git', 'credentials')):
        data, why = read_file(p, (home,), 'link para fora do HOME')
        if data is None:
            if why != MISSING: out.append(Source(None, tilde(p), os.path.basename(p), skip=why))
            continue
        hosts, run = {}, None          # run: (first, last) of the unclear lines in a row, listed as one
        for n, raw in enumerate(_no_bom(data).split(b'\n') + [None], 1):
            got = None
            if raw is not None:
                raw = raw.strip()
                if not raw: continue
                try: got = git_credential_line(raw.decode('utf-8'))
                except UnicodeDecodeError: got = None
                if got is None:
                    run = (run[0], n) if run else (n, n)
                    continue
            if run:
                out.append(Source(None, tilde(p), _unnamed(*run), skip=UNRECOGNIZED))
                run = None
            if got is None: break
            host, value = got
            seen = hosts.setdefault(host, [])
            if value in seen: continue
            seen.append(value)
            name = host if len(seen) == 1 else f'{host} ({len(seen)})'
            skip = check_value(value)
            out.append(Source(None, tilde(p), clean_name(name), 'token', None, None if skip else value, skip,
                              shared_with=instances[:SHARED_MAX]))
        del data
    return out


def gh_env(cfg):
    """gh's environment for an instance: ours, the instance's "gh" tool env over it (its GH_CONFIG_DIR), no env token."""
    env = {k: v for k, v in os.environ.items() if k not in GH_ENV_DROP}
    for t in (cfg or {}).get('tools') or []:
        if isinstance(t, dict) and t.get('kind') == 'cli' and t.get('name') == 'gh':
            env.update({str(k): os.path.expanduser(str(v)) for k, v in (t.get('env') or {}).items() if k not in GH_ENV_DROP})
    env['GIT_TERMINAL_PROMPT'] = '0'
    env['GH_PROMPT_DISABLED'] = '1'
    return env


def gh_config_dir(env):
    if env.get('GH_CONFIG_DIR'): return os.path.abspath(os.path.expanduser(env['GH_CONFIG_DIR']))
    xdg = env.get('XDG_CONFIG_HOME') or os.path.join(env.get('HOME') or os.path.expanduser('~'), '.config')
    return os.path.join(xdg, 'gh')


def _gh(env, *args):
    exe = shutil.which('gh', path=env.get('PATH'))
    if not exe: return None
    try:
        r = subprocess.run([exe, *args], env=env, capture_output=True, timeout=GH_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def gh_sources(roots, notes):
    """The tokens gh keeps, per gh config (the default one and each instance's own), per host and account."""
    configs = {}         # config dir -> (env, owner instance or None, instances that use it)
    default_env = gh_env(None)
    configs[gh_config_dir(default_env)] = (default_env, None, [])
    for name, root in roots:
        env = gh_env(instance_config(root))
        d = gh_config_dir(env)
        if d in configs: configs[d][2].append(name)
        else: configs[d] = (env, name, [name])
    if not shutil.which('gh', path=default_env.get('PATH')):
        notes.append('gh: nao encontrado neste computador')
        return []
    out = []
    default_dir = gh_config_dir(default_env)
    for d, (env, owner, users) in configs.items():
        if d != default_dir and not os.path.isdir(d): continue
        raw = _gh(env, 'auth', 'status', '--json', 'hosts')
        if raw is None:
            notes.append(f'gh{"" if owner is None else " de " + owner}: o `gh auth status --json hosts` nao respondeu '
                         '(gh antigo ou sem login): nada lido dele')
        try: doc = json.loads(raw) if raw else {}
        except ValueError: doc = {}
        hosts = doc.get('hosts') if isinstance(doc, dict) else None
        if not isinstance(hosts, dict): hosts = {}
        where = '' if owner is None else f', {tilde(d)}'
        for host in sorted(hosts):
            accounts = [a for a in (hosts[host] or []) if isinstance(a, dict) and a.get('login')]
            for n, acc in enumerate(sorted(accounts, key=lambda a: (not a.get('active'), str(a.get('login')))), 1):
                if str(acc.get('tokenSource') or '').upper() in GH_ENV_DROP: continue
                token = _gh(env, 'auth', 'token', '--hostname', str(host), '--user', str(acc['login']))
                value = (token or b'').strip()
                conta = '' if len(accounts) == 1 else f', conta {n}'
                name = clean_name(f'Login do gh ({host}{conta})')
                path = f'gh ({host}{conta}{where})'
                skip = 'o gh nao entregou o token' if token is None else check_value(value)
                out.append(Source(owner, path, name, 'token', None, None if skip else value, skip,
                                  shared_with=(users if owner is None else [])[:SHARED_MAX]))
    return out


def discover():
    """(sources, roots, notes): everything found on this computer; values only in memory."""
    roots = instance_roots()
    names = sorted({n for n, _ in roots})
    notes, out, own = [], [], set()
    inside = tuple(os.path.realpath(r) for _n, r in roots)
    for name, root in roots:
        out += env_sources(name, root, own, inside)
    out += git_credential_sources(names)
    out += gh_sources(roots, notes)
    for s in out:
        if s.value is not None and s.value in own: s.value, s.skip = None, OWN_KEY_SKIP
    own.clear()
    notes.append('az: fica de fora desta fase (o token do az se renova sozinho)')
    return out, roots, notes


def group(sources):
    """(items, ignored): the same value in two places is one item (grouped by the value itself, in memory)."""
    items, by_value, ignored = [], {}, []
    for s in sources:
        if s.skip or not s.value:
            ignored.append(s)
            continue
        it = by_value.get(s.value)
        if it is None:
            it = by_value[s.value] = Item(s)
            items.append(it)
        place = (s.instance, s.path, s.shared_with, '' if s.name == it.name else s.name)
        if all((p[0], p[1]) != (s.instance, s.path) for p in it.places): it.places.append(place)
    by_value.clear()
    return items, ignored


# ---------------------------------------------------------------- sending

def _post(client, body, sleep, say):
    for attempt in range(RETRIES + 1):
        try:
            return client.inbox_send(body)
        except vault.VaultError as e:
            if e.status != 429 or attempt == RETRIES: raise
            wait = e.retry_after if e.retry_after is not None else int(vault._testing('PLANOU_VAULT_RETRY_S') or RETRY_DEFAULT_S)
            wait = max(0, min(int(wait), RETRY_MAX_S))
            say(f'o Planou pediu para esperar (limite por minuto): esperando {wait} s')
            sleep(wait)


def _state(status, answer):
    st = answer.get('state')
    if st == 'accepted': return ACCEPTED
    if st == 'refused': return REFUSED
    if status == 201 or not answer.get('merged'): return SENT
    return MERGED


def send(client, items, host, box=None, digest_key=None, sleep=time.sleep, say=print):
    """Seals and sends each item; sets item.state. Raises Stopped when Planou refuses for all (no inbox, no scope, full)
    or the network fails; the items not sent keep NOT_SENT."""
    box = box or vault.sodium()
    for it in items: it.state = NOT_SENT
    try:
        key = client.inbox_key()
    except vault.VaultError as e:
        raise _stopped(e, len(items)) from None
    if key.get('format') != vault.FORMAT: raise Stopped(0, f'caixa de entrada num formato desconhecido: {key.get("format")!r}')
    try: pk = vault.unb64(key.get('public_key'), vault.PUBLIC_BYTES, 'chave da caixa')
    except vault.OpenError as e: raise Stopped(0, str(e)) from None
    ws = key.get('workspace_id')
    for i, it in enumerate(items):
        try:
            sealed = vault.b64(vault.seal_for_inbox(it.value, ws, pk, box))
            digest = vault.b64(vault.inbox_digest(it.value, digest_key, box))
        except Exception as e:      # noqa: BLE001  the type only, never a message that could carry anything
            it.state, it.note = INVALID, f'nao selou ({type(e).__name__})'
            continue
        places, extra = it.places[:PLACES_MAX], len(it.places) - PLACES_MAX
        if extra > 0: it.note = f'{extra} lugares a mais ignorados (o Planou guarda {PLACES_MAX})'
        by_inst = {}
        for inst, path, shared, _label in places: by_inst.setdefault(inst, []).append({'path': path, 'shared_with': list(shared)})
        first = None
        try:
            for inst, files in by_inst.items():
                for k in range(0, len(files), FILES_PER_POST):
                    body = {'name': it.name, 'kind': it.kind, 'env_var': it.env_var, 'instance': inst, 'host': host,
                            'files': files[k:k + FILES_PER_POST], 'digest': digest, 'sealed': sealed}
                    status, answer = _post(client, body, sleep, say)
                    if first is None: first = _state(status, answer)
            it.state = first or SENT
        except vault.VaultError as e:
            if e.status == 422:
                it.state, it.note = (first or INVALID), (it.note or 'o Planou recusou o formato (422)')
                continue
            if first is not None: it.state = first
            raise _stopped(e, sum(1 for x in items[i:] if x.state == NOT_SENT)) from None
        finally:
            del sealed
    return items


def _stopped(e, left):
    if e.status == 404 and e.code == 'inbox_missing':
        return Stopped(404, 'o cofre ainda nao tem caixa de entrada: destranque o cofre uma vez no Planou '
                            '(Configuracoes > Cofre) e rode de novo')
    if e.status == 403 and e.code == 'forbidden_scope':
        return Stopped(403, 'a chave desta instancia nao tem o escopo vault:inbox: pegue uma chave entregue neste '
                            'computador (Gerar chave nova, em Computador na ficha do funcionario no Planou, que o '
                            'provisionador retira; ou scripts/connect-agent.sh); a de "Emitir nova chave" nao serve')
    if e.status == 409 and e.code == 'inbox_full':
        return Stopped(409, f'a caixa de entrada esta cheia (200 esperando): {left} ficaram sem enviar; aceite ou recuse '
                            'no Planou e rode de novo')
    if e.status == 429:
        return Stopped(429, f'o Planou continuou pedindo para esperar: {left} ficaram sem enviar; rode de novo daqui a pouco')
    if e.status == 0: return Stopped(0, f'{e.message}; {left} ficaram sem enviar')
    return Stopped(e.status, f'o Planou respondeu {e.status} ({e.code}); {left} ficaram sem enviar')


# ---------------------------------------------------------------- the report

def report(items, ignored, notes, roots, host, dry_run, say=print):
    say(f'Procurando em {host} ({len({n for n, _ in roots})} instancias). So os nomes aparecem, nunca o valor.')
    say('')
    for it in items:
        say(f'  {it.state:<20} {it.name}' + (f'  ({it.note})' if it.note else ''))
        for inst, path, _shared, label in it.places:
            say(f'  {"":<20}   {inst + ": " if inst else ""}{path}' + (f' ({label})' if label else ''))
    if ignored:
        say('')
        say('Ignorados:')
        for s in ignored:
            say(f'  {s.name}  {s.instance + ": " if s.instance else ""}{s.path}  ({s.skip})')
    say('')
    for n in notes: say(n)


def summary(items, dry_run, say=print):
    if dry_run:
        say(f'--dry-run: {len(items)} para enviar, nada foi enviado. Rode `cofre importar` para mandar.')
    else:
        counts = {}
        for it in items: counts[it.state] = counts.get(it.state, 0) + 1
        order = (SENT, MERGED, ACCEPTED, REFUSED, INVALID, NOT_SENT)
        parts = [f'{counts[s]} {s}' for s in order if counts.get(s)]
        say(('Resultado: ' + ', '.join(parts) + '.') if parts else 'Nada para enviar.')
        if counts.get(SENT) or counts.get(MERGED): say('Aceite ou recuse em Time > Credenciais, no Planou.')
    say('Nada foi apagado neste computador (apagar o arquivo depois do primeiro uso fica para a fase seguinte).')


def host():
    h = socket.gethostname().replace('@', '')
    return ''.join(c for c in h if c.isprintable())[:255] or None

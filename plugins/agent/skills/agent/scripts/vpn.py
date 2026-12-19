#!/usr/bin/env python3
"""vpn: the company VPN of an instance, the same way on any computer (PLN1279).

  vpn [--agent NOME] status                    connected or not, no credential and no network of the company touched
  vpn [--agent NOME] up [--otp-stdin] [--task PID]
                                               connects when it is not connected. User and password come from Planou's
                                               credential vault (cofre, one delivery each); a credential that is not
                                               there yet falls back to the local file of the config, with a warning.
                                               The 2FA code is asked only when the server asks for one: exit 10 says so
                                               and the session asks the person on Planou, then runs `up --otp-stdin`
                                               with the code on the standard input (in a terminal, `up` asks hidden).
                                               One attempt per call, never a retry loop (a gateway locks the account).
                                               One `up` at a time per instance (a lock in its cache folder): a second
                                               one waits for the first and then answers "ja conectada", without a
                                               second attempt, delivery or 2FA code. When the first ended without
                                               connecting, the second exits 1 and does not try again (the server may
                                               lock the account): it reads a mark the first wrote (vpn-up.failed).
                                               A `up` stopped by a signal says whether the VPN stayed connected.
  vpn [--agent NOME] down                      disconnects; only by hand, never by itself (another worker may be using it)

The instance declares its VPN in the "vpn" object of its config.json (edited on the machine only):

  kind "openconnect": the VPN runs here, by openconnect, as a transient systemd unit that outlives this command
    server        host[:port] of the gateway
    protocol      openconnect's --protocol (default anyconnect)
    servercert    pin of the server certificate (openconnect's --servercert), when the server sends no full chain
    credentials   {"user": "<credencial>", "password": "<credencial>"}: id, slug or name on Planou's vault
    fallback_env  a local env file (0600) with the user and the password, used while the vault has no such credential
                  (NAME=value; one pair of quotes around the value is not part of it, as in a shell: '...' as written,
                  "..." with a backslash before a backslash, ", $ or ` dropped; without quotes, as written)
    fallback_keys {"user": "VPN_USER", "password": "VPN_PASS"}: the names in that file (these are the defaults)
    otp           "never" (default), "always" (the server always asks: no attempt without the code) or "on_challenge"
                  (tries with the password; when the log matches `challenge`, exit 10)
    challenge     regex of what openconnect logs when the server asks for a code (otp "on_challenge")
    interface     the tunnel interface, given to openconnect (default: vpn-<8 hex digits of the instance name>, one per
                  instance, so the VPN of one company is never taken for the VPN of another)
    unit          the systemd unit (default agent-vpn-<instance>); connected = the interface exists and the unit is active
    root          "wsl" (wsl.exe -u root, the default under WSL; needs WSL_DISTRO_NAME in the environment, else exit
                  12) or "sudo" (sudo -n, the default elsewhere)
    wait_s        how long to wait for the interface (default 25); the wait ends early when the unit is gone
  kind "manual": the client belongs to the person (a ZTNA or a VPN client on Windows); this command only looks
    status        the command (a list, no shell) that tells the state; its output is never printed
    connected     regex that the output of `status` matches when connected
    up, down      optional commands (lists) that turn it on and off without the person
    ask           what to ask the person when it is off (one line: which client to turn on, where to log in)
  client          the name of the program the VPN needs (for the person and for the restore check)

The password goes from memory to a root-only file on /run that the unit reads and that is removed as soon as the
tunnel is up or failed, also when this command is stopped by a signal (one that comes during the removal does not
skip it); the code goes the same way. The file is written by a child, and the removal only runs once that child is
over and collected (its input closed, then SIGTERM, then SIGKILL of its whole process group under sudo), so a write cut short by a signal or by the time limit
does not land after the removal. sudo runs in a process group of its own: it drops a SIGTERM that comes from its own
group instead of passing it on to the command. When the child had to be killed (under root "wsl", also ended by
SIGTERM), the write may still be alive and the command says so. The removal is checked: when it fails, the command says so, with the path.
Neither goes to an argument, this command's output, a log or Planou. What the server logs on a failure is printed
without the lines that name a password, a token or a cookie and with the user, the password and the code masked, also
in base64 and URL-encoded (the forms of the vault's mask, cofre.mask_pairs).

Exit: 0 connected (status, up) or disconnected (down); 1 not connected (also: another `up` of the instance still
running past the wait); 2 usage or config; 10 the server needs the 2FA code; 11 the person has to act (manual client,
or a refused code); 12 a program is missing or root is not available (root "wsl" without WSL_DISTRO_NAME included);
13 no credential (neither on the vault nor in the local file) or a credential with a line break or a null byte in it;
129, 130 or 143 stopped by SIGHUP, SIGINT or SIGTERM (the password file is removed first).
"""
import argparse, contextlib, fcntl, getpass, hashlib, json, os, re, shutil, signal, stat, subprocess, sys, time

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS not in sys.path: sys.path.insert(0, SCRIPTS)

KINDS = ('openconnect', 'manual')
OTP_MODES = ('never', 'always', 'on_challenge')
ROOTS = ('wsl', 'sudo')
STR_KEYS = ('kind', 'server', 'protocol', 'servercert', 'fallback_env', 'otp', 'challenge', 'interface', 'unit', 'root',
            'connected', 'ask', 'client')
ARGV_KEYS = ('status', 'up', 'down')
KEYS = set(STR_KEYS) | set(ARGV_KEYS) | {'credentials', 'fallback_keys', 'wait_s'}
NAME_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,60}')
UNIT_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.@-]{0,80}')
IFACE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,14}')
SERVER_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9.-]*(:\d{1,5})?(/[A-Za-z0-9._~/-]*)?')
PROTOCOL_RE = re.compile(r'[a-z][a-z0-9-]{0,20}')
PIN_RE = re.compile(r'[A-Za-z0-9:+/=_-]{8,200}')
OTP_RE = re.compile(r'[A-Za-z0-9]{4,12}')
CHALLENGE = (r'\bchallenge\b|one-time (?:password|passcode|code)|\b2fa\b|two-factor|verification code|token code|'
             r'\bfortitoken\b')      # never a loose "otp" or "token": a URL or an option name has those
SENSITIVE = re.compile(r'password|passwd|senha|token|cookie|secret', re.I)
FALLBACK_KEYS = {'user': 'VPN_USER', 'password': 'VPN_PASS'}
OPENCONNECT = ('openconnect', '/usr/sbin/openconnect', '/usr/local/sbin/openconnect')
VPNC_SCRIPTS = ('/usr/share/vpnc-scripts/vpnc-script', '/etc/vpnc/vpnc-script')
CMD_TIMEOUT_S = 30
REAP_S = 3               # each wait for the child that writes the password file to end, once it has to end
LOG_LINES, LOG_SHOWN = 40, 15
SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
LOCK_NAME, LOCK_POLL_S = 'vpn-up.lock', 0.2
FAILED_NAME = 'vpn-up.failed'     # the attempt that ended without connecting writes the time here (a second `up` reads it)
DEAD_PROBES = 2          # the unit seen gone this many times in a row ends the wait (one odd answer does not)
EXIT_OFF, EXIT_USAGE, EXIT_OTP, EXIT_PERSON, EXIT_PROGRAM, EXIT_CREDENTIAL = 1, 2, 10, 11, 12, 13


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def say(msg): print(f'vpn: {msg}', file=sys.stderr)


# ---------------------------------------------------------------- the config block

def _argv(v): return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)


def problems(block):
    """What is wrong in a "vpn" block, as sentences (schema.validate turns them into errors). Values are never quoted."""
    if not isinstance(block, dict): return ['"vpn" precisa ser um objeto ({"kind": "openconnect" | "manual", ...})']
    err = []
    kind = block.get('kind')
    if kind not in KINDS: err.append(f'"vpn.kind" precisa ser um de: {", ".join(KINDS)}')
    for k in sorted(set(block) - KEYS):
        if not k.startswith('_'): err.append(f'"vpn.{k}": chave desconhecida ({", ".join(sorted(KEYS))})')
    for k in STR_KEYS:
        if k in block and not (isinstance(block[k], str) and block[k].strip()): err.append(f'"vpn.{k}" precisa ser um texto')
    for k in ARGV_KEYS:
        if k in block and not _argv(block[k]):
            err.append(f'"vpn.{k}" precisa ser o comando como lista de textos (["programa", "argumento"]), sem shell')
    def text(k): return block[k] if isinstance(block.get(k), str) else None
    for k, rx, what in (('unit', UNIT_RE, 'um nome de unit do systemd'), ('interface', IFACE_RE, 'um nome de interface'),
                        ('protocol', PROTOCOL_RE, 'um protocolo do openconnect'), ('servercert', PIN_RE, 'o pino do certificado'),
                        ('server', SERVER_RE, 'host[:porta] do servidor')):
        if text(k) and not rx.fullmatch(text(k)): err.append(f'"vpn.{k}" precisa ser {what}')
    if text('otp') and text('otp') not in OTP_MODES: err.append(f'"vpn.otp" precisa ser um de: {", ".join(OTP_MODES)}')
    if text('root') and text('root') not in ROOTS: err.append(f'"vpn.root" precisa ser um de: {", ".join(ROOTS)}')
    for k in ('challenge', 'connected'):
        if text(k):
            try: re.compile(text(k))
            except re.error: err.append(f'"vpn.{k}" precisa ser uma expressao regular valida')
    w = block.get('wait_s')
    if 'wait_s' in block and (isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 < w <= 300):
        err.append('"vpn.wait_s" precisa ser um numero de segundos entre 1 e 300')
    for k in ('credentials', 'fallback_keys'):
        v = block.get(k)
        if k in block and not (isinstance(v, dict) and set(v) <= {'user', 'password'}
                               and all(isinstance(x, str) and x.strip() for x in v.values())):
            err.append(f'"vpn.{k}" precisa ser {{"user": "<nome>", "password": "<nome>"}}')
    if kind == 'openconnect':
        if not text('server'): err.append('"vpn.server" e obrigatorio com kind "openconnect"')
        if not block.get('credentials') and not text('fallback_env'):
            err.append('"vpn": com kind "openconnect" declare "credentials" (os nomes no cofre) ou "fallback_env"')
    if kind == 'manual':
        if 'status' not in block: err.append('"vpn.status" e obrigatorio com kind "manual" (o comando que diz o estado)')
        if not text('connected'): err.append('"vpn.connected" e obrigatorio com kind "manual" (regex da saida conectada)')
    return err


def default_iface(name):
    """The tunnel interface of an instance that declares none: its own, by the name, within the 15 characters of the
    kernel (a cut name would be the same for two instances with the same beginning)."""
    return 'vpn-' + hashlib.sha256(name.encode('utf-8')).hexdigest()[:8]


class Vpn:
    def __init__(self, name, root, block):
        bad = problems(block)
        if bad: raise Stop(EXIT_USAGE, '; '.join(bad))
        self.name, self.root_dir, self.c = name, root, block
        self.kind = block['kind']
        self.unit = block.get('unit') or f'agent-vpn-{name}'
        self.iface = block.get('interface') or default_iface(name)
        self.otp = block.get('otp') or 'never'
        self.wait_s = block.get('wait_s') or 25
        self.infile = f'/run/{self.unit}.in'

    def label(self): return f'VPN {self.name}'


def load(name):
    """The Vpn of an instance, from the "vpn" block of its config.json."""
    name = name or os.environ.get('TEAM_AGENT') or ''
    if not NAME_RE.fullmatch(name):
        raise Stop(EXIT_USAGE, 'qual funcionario? use --agent <nome> (ou rode dentro da sessao dele, com TEAM_AGENT)')
    from watch_core import config as wc
    root = wc.agent_root(name)
    try:
        with open(os.path.join(root, 'config', 'config.json'), encoding='utf-8') as f: raw = json.load(f)
    except (OSError, ValueError):
        raise Stop(EXIT_USAGE, f'instancia {name}: config.json nao abriu neste computador') from None
    if not isinstance(raw, dict) or 'vpn' not in raw:
        raise Stop(EXIT_USAGE, f'instancia {name}: sem bloco "vpn" no config.json (esta instancia nao declara VPN)')
    return Vpn(name, root, raw['vpn'])


# ---------------------------------------------------------------- the outside (tests replace these)

def _run(argv, input=None, timeout=CMD_TIMEOUT_S):
    """(code, output) of a command run without a shell; 127 when it does not exist, 124 past the timeout."""
    try:
        p = subprocess.run(argv, input=input, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.returncode, p.stdout.decode('utf-8', 'replace')
    except FileNotFoundError:
        return 127, ''
    except subprocess.TimeoutExpired:
        return 124, ''
    except OSError:
        return 126, ''


def _spawn(argv, own_group=False):
    """A child with its three streams as pipes (stderr into stdout), no shell. The caller collects it. own_group: the
    child leads a process group of its own, in the same session (so sudo still finds the terminal and what it keeps by
    session): a signal of the terminal no longer reaches it, and one sent by this process comes from another group."""
    group = {} if not own_group else {'process_group': 0} if sys.version_info >= (3, 11) else {'preexec_fn': os.setpgrp}
    return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **group)


def _iface_up(name): return os.path.isdir(os.path.join('/sys/class/net', name))


def _unit_active(unit):
    """The systemd unit is running (no root needed to ask)."""
    return _run(['systemctl', 'is-active', '--quiet', unit])[0] == 0


def _unit_gone(unit):
    """systemd says the unit is not running (failed, inactive or collected). A question that got no answer (systemctl
    missing or past the timeout) is not a "gone"."""
    return _run(['systemctl', 'is-active', '--quiet', unit])[0] not in (0, 124, 126, 127)


def _sleep(s): time.sleep(s)


def _now(): return int(time.time())


def _which(names):
    for n in names:
        found = shutil.which(n) if os.sep not in n else (n if os.access(n, os.X_OK) else None)
        if found: return found
    return None


def _is_wsl(): return bool(os.environ.get('WSL_DISTRO_NAME')) and bool(shutil.which('wsl.exe'))


def asroot(v):
    """The prefix that runs a command as root: wsl.exe -u root under WSL (no password), else sudo -n (never asks)."""
    mode = v.c.get('root') or ('wsl' if _is_wsl() else 'sudo')
    if mode == 'wsl':
        distro = os.environ.get('WSL_DISTRO_NAME')
        if not distro:          # never a guessed distro: root would run somewhere else
            raise Stop(EXIT_PROGRAM, f'{v.label()}: root "wsl" sem WSL_DISTRO_NAME no ambiente (o comando nao esta rodando '
                                     f'dentro do WSL, ou o ambiente veio sem a variavel): nao sei em qual distro rodar como root')
        return ['wsl.exe', '-d', distro, '-u', 'root', '-e']
    return ['sudo', '-n']


# ---------------------------------------------------------------- credentials

def _clean(v, k, value):
    """A credential as one line: the line break at the end is not part of it (a credential pasted with one would send
    an empty line as the 2FA code and escape the mask of the log); a line break in the middle or a null byte is refused.
    The value is never shown."""
    value = value.rstrip('\r\n')
    if any(c in value for c in '\r\n\0'):
        raise Stop(EXIT_CREDENTIAL, f'{v.label()}: {"usuario" if k == "user" else "senha"} com quebra de linha no meio ou byte '
                                    f'nulo: corrija a credencial na origem (cofre do Planou ou arquivo local)')
    return value


def _from_vault(v, refs, task):
    """{'user': str, 'password': str} for the refs the vault delivered, and the reason it did not for the others.
    Stop (exit 13) when a delivered value is not one line."""
    got, why = {}, {}
    try:
        import cofre
        inst = cofre.Instance(v.name)
        keys, client = inst.keys(), inst.client()
        task = task or inst.current_task()
    except Exception as e:      # cofre.Stop (no key, no libsodium), an import that failed: the local file still works
        return got, {k: getattr(e, 'message', None) or type(e).__name__ for k in refs}
    for k, ref in refs.items():
        try:
            _meta, raw = cofre.deliver(inst, client, ref, task, keys)
            value = raw.decode('utf-8', 'surrogateescape')
        except Exception as e:
            why[k] = getattr(e, 'message', None) or type(e).__name__
            continue
        value = _clean(v, k, value)         # outside the try: a refusal is not a reason to go to the local file
        if value: got[k] = value
        else: why[k] = 'credencial vazia'
    return got, why


def _unquote(val):
    """The value of a line of the env file. One pair of quotes around it is not part of it, as a shell would read the
    line: '...' as written; in "..." a backslash before \\, ", $ or ` goes. Only a matching pair counts (a value that
    just ends in a quote keeps it). Without the pair, the value as written."""
    s = val.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in '"\'':
        return re.sub(r'\\([\\"$`])', r'\1', s[1:-1]) if s[0] == '"' else s[1:-1]
    return val


def _from_file(v, wanted):
    """The values of the local env file (0600 or 0400), by the names of fallback_keys; {} without the file."""
    path = v.c.get('fallback_env')
    if not path: return {}
    path = os.path.expanduser(path)
    try:
        st = os.stat(path)
    except OSError:
        return {}
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise Stop(EXIT_CREDENTIAL, f'{v.c["fallback_env"]}: a permissao precisa ser 600 (chmod 600)')
    names = dict(FALLBACK_KEYS, **(v.c.get('fallback_keys') or {}))
    out = {}
    try:
        with open(path, encoding='utf-8', errors='surrogateescape') as f:
            for line in f:
                key, sep, val = line.rstrip('\r\n').partition('=')
                for k in wanted:
                    if sep and key.strip() == names[k]:
                        out[k] = _unquote(val).strip() if k == 'user' else _unquote(val)
    except OSError:
        return {}
    return {k: x for k, x in out.items() if x}


def credentials(v, task=None):
    """(user, password): from the vault; what it does not have comes from the local file, with a warning."""
    refs = {k: r for k, r in (v.c.get('credentials') or {}).items()}
    got, why = _from_vault(v, refs, task) if refs else ({}, {})
    missing = [k for k in ('user', 'password') if k not in got]
    if missing:
        local = _from_file(v, missing)
        for k in missing:
            value = _clean(v, k, local[k]) if k in local else ''
            if not value: continue
            got[k] = value
            ref = refs.get(k)
            say(f'{v.label()}: {"usuario" if k == "user" else "senha"} veio do arquivo local ({v.c["fallback_env"]}), nao do '
                f'cofre' + (f' (credencial {ref!r}: {why.get(k) or "nao entregue"})' if ref else ' (sem nome de credencial no config)')
                + '; ponha no cofre do Planou para funcionar em outro computador')
    missing = [k for k in ('user', 'password') if k not in got]
    if missing:
        names = ', '.join(repr(refs[k]) if k in refs else k for k in missing)
        raise Stop(EXIT_CREDENTIAL, f'{v.label()}: sem credencial ({names}): nao esta no cofre deste funcionario nem no arquivo local')
    return got['user'], got['password']


# ---------------------------------------------------------------- state

def connected(v):
    """openconnect: the interface of this instance exists and its unit is running. The interface alone says nothing: it
    may be the tunnel of another instance (two with the same "interface") or one left behind."""
    if v.kind == 'openconnect': return _iface_up(v.iface) and _unit_active(v.unit)
    code, out = _run(v.c['status'])
    if code in (124, 126, 127):
        raise Stop(EXIT_PROGRAM, f'{v.label()}: o comando de estado nao rodou ({os.path.basename(v.c["status"][0])}'
                                 f'{": passou do tempo" if code == 124 else ": nao existe neste computador"})')
    return bool(re.search(v.c['connected'], out))


def cmd_status(v, _a):
    on = connected(v)
    print(f'{v.label()}: {"conectada" if on else "desconectada"}')
    return 0 if on else EXIT_OFF


# ---------------------------------------------------------------- up

def read_otp(v, a):
    """The code from the standard input (--otp-stdin; hidden when that is a terminal), or asked hidden in a terminal
    when the server always asks for one; None when there is none (otp "on_challenge" tries with the password first)."""
    tty = sys.stdin.isatty()
    if a.otp_stdin and not tty:
        code = sys.stdin.readline().strip()
    elif a.otp_stdin or (tty and v.otp == 'always'):
        code = getpass.getpass('Codigo 2FA: ').strip()
    else:
        return None
    if not OTP_RE.fullmatch(code): raise Stop(EXIT_USAGE, 'codigo 2FA fora do formato (4 a 12 letras ou numeros)')
    return code


def need_otp(v):
    print(f'{v.label()}: 2FA necessario (codigo). Peca o codigo a pessoa pelo Planou e, com a resposta, rode '
          f'`vpn --agent {v.name} up --otp-stdin` com o codigo na entrada padrao (nunca em argumento, arquivo ou log). '
          f'O codigo vence rapido: uma tentativa por codigo.')
    return EXIT_OTP


def _forms(secret):
    """A secret as a log may show it: as is and, by the vault's own mask (cofre.mask_pairs), in base64 and URL-encoded."""
    forms = {secret} if len(secret) >= 3 else set()
    try:
        import cofre
        forms.update(f.decode('utf-8', 'surrogateescape')
                     for f, _repl in cofre.mask_pairs('vpn', secret.encode('utf-8', 'surrogateescape')))
    except Exception:           # cofre did not import on this computer: the value as is is still masked
        pass
    return forms


def scrub(text, secrets):
    """The log of a failed connection without the lines that name a secret and with the values masked, in every form
    of _forms (the longest first: a form inside another never leaves a piece behind)."""
    forms = sorted({f for s in secrets if s for f in _forms(s)}, key=len, reverse=True)
    out = []
    for line in text.splitlines():
        if SENSITIVE.search(line): continue
        for f in forms: line = line.replace(f, '[oculto]')
        out.append(line)
    return out


class _Signalled(Exception):
    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


class _Guard:
    """The handler of SIGNALS while the password file may exist. The first signal is kept (signum). It raises
    _Signalled once, and only while armed (the block that writes the file and waits): a signal that comes later, when
    the removal is about to run or running, is only kept, so nothing skips the removal. stray: the child that writes
    the file did not end in a way that says its command ended too, so the file may come back after the removal."""
    def __init__(self): self.armed, self.signum, self.stray = False, None, False

    def __call__(self, signum, _frame):
        if self.signum is None: self.signum = signum
        if self.armed:
            self.armed = False
            raise _Signalled(signum)

    def arm(self):
        """Armed again; a signal kept meanwhile is raised here."""
        self.armed = True
        if self.signum is not None:
            self.armed = False
            raise _Signalled(self.signum)


def _kill_group(p):
    """SIGKILL to the process group the child leads (_spawn own_group): what sudo left running when it was killed dies
    with it, so a late write never lands after the removal."""
    pid = getattr(p, 'pid', None)
    if isinstance(pid, int) and pid > 1:
        with contextlib.suppress(OSError): os.killpg(pid, signal.SIGKILL)


def _group_gone(p, probes=20):
    """No process left in the group of the child (after SIGKILL: the last ones are being collected by init). False
    when there is no group to ask about or one is still there after a short bounded wait."""
    pid = getattr(p, 'pid', None)
    if not (isinstance(pid, int) and pid > 1): return False
    for _ in range(probes):
        try: os.killpg(pid, 0)
        except ProcessLookupError: return True
        except OSError: return False
        time.sleep(0.05)
    return False


def _reap(p, relays):
    """Ends the child that writes the password file and collects it, each wait bounded by REAP_S: its input closed
    (the write ends by itself), then SIGTERM, then SIGKILL. True when what it started as root is over too: it ended by
    itself, or by a SIGTERM that it passes on to its command and waits for (relays: sudo does when the signal comes
    from outside its process group, which is why _spawn gives it its own; nothing says wsl.exe does). Past that, the
    command may outlive the child and still write the file."""
    ended = None
    for step in ('eof', 'terminate', 'kill'):
        try:
            if step == 'kill' and relays: _kill_group(p)       # sudo's group: also what it left running, even a late sh
            if step != 'eof': getattr(p, step)()
            elif p.stdin: p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=REAP_S); ended = step; break
        except subprocess.TimeoutExpired:
            continue
    with contextlib.suppress(OSError, ValueError):
        if p.stdout: p.stdout.close()
    return ended == 'eof' or (relays and (ended == 'terminate' or (ended == 'kill' and _group_gone(p))))


def write_infile(v, root, data, guard):
    """Writes the password file as root, by a child. (code, output): 127 when the program does not exist, 124 past
    the timeout. It only returns, or lets a signal through, with the child over and collected, so the removal that
    follows never runs before a write that is still on its way. guard.stray: the write may still be alive (_reap).
    A signal while the child is started or collected is only kept (raised by the caller's guard.arm()): raised there,
    it would leave a child that nobody holds."""
    guard.armed = False
    sudo = root[0] == 'sudo'
    try:
        p = _spawn(root + ['sh', '-c', 'umask 077; exec cat > "$1"', 'sh', v.infile], own_group=sudo)
    except FileNotFoundError:
        return 127, ''
    except OSError:
        return 126, ''
    try:
        try:
            guard.arm()             # a signal from here to the end of the write stops the write
            out, _err = p.communicate(data, timeout=CMD_TIMEOUT_S)
            return p.returncode, (out or b'').decode('utf-8', 'replace')
        except subprocess.TimeoutExpired:
            return 124, ''
        finally:
            guard.armed = False     # alone here: a signal that comes right at this line does not skip the collection
    finally:
        if not _reap(p, sudo): guard.stray = True


def remove_infile(v, root):
    """Removes the password file as root and checks that it worked (one more try when it did not); says so when the
    file may still be there. True when removed."""
    code = None
    for _ in range(2):
        code, _out = _run(root + ['rm', '-f', v.infile])
        if code == 0: return True
    say(f'{v.label()}: ATENCAO: nao consegui apagar o arquivo da senha ({v.infile}; o rm saiu com {code}). Ele pode ter '
        f'ficado para tras: avise a pessoa para apagar como root (rm -f {v.infile})')
    return False


def _lock_limit(v): return v.wait_s + 5 * CMD_TIMEOUT_S + 3 * REAP_S      # what one `up` may take, with room


def _failed_path(v): return os.path.join(v.root_dir, 'cache', FAILED_NAME)


def _mark_failed(v, on):
    """The attempt that holds the lock says how it ended: the mark is there only when it ended without connecting."""
    try:
        if on:
            path = _failed_path(v)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f'{path}.{os.getpid()}.tmp'          # same folder, so the replace is atomic: a reader sees all of it or none
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # as the lock: 0600 from the start
                with os.fdopen(fd, 'w') as f: f.write(str(_now()))
                os.replace(tmp, path)
            except BaseException:
                with contextlib.suppress(OSError): os.unlink(tmp)
                raise
        else: os.unlink(_failed_path(v))
    except FileNotFoundError: pass
    except OSError: pass            # without the mark the second `up` behaves as before the mark existed


def _failed_just_now(v):
    """An attempt of this instance ended without connecting no longer ago than one `up` may take (_lock_limit)."""
    try:
        with open(_failed_path(v)) as f: when = int(f.read().strip())
    except (OSError, ValueError): return False
    return 0 <= _now() - when <= _lock_limit(v)


@contextlib.contextmanager
def up_lock(v):
    """One `up` at a time per instance, on any session of this computer: two at once would stop each other's unit and
    spend two deliveries and two 2FA codes. The second waits here and then finds the VPN connected. The lock is an
    flock on a file of the instance's cache folder; it goes with the process and no child inherits it."""
    path = os.path.join(v.root_dir, 'cache', LOCK_NAME)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        raise Stop(EXIT_PROGRAM, f'{v.label()}: nao consegui abrir a trava do up ({type(e).__name__})') from None
    try:
        deadline, told = time.monotonic() + _lock_limit(v), False
        waited = False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except OSError:
                if time.monotonic() >= deadline:
                    raise Stop(EXIT_OFF, f'{v.label()}: outro `up` desta instancia ainda esta em andamento neste computador; '
                                         f'nao tentei conectar (nao repita agora: confira depois com status)') from None
                if not told:
                    say(f'{v.label()}: outro `up` desta instancia em andamento; esperando ele terminar'); told = waited = True
                time.sleep(LOCK_POLL_S)
        yield waited                # True: this one waited for another `up` of the instance
    finally:
        os.close(fd)


def up_openconnect(v, a, waited=False):
    if connected(v):
        print(f'{v.label()}: ja conectada'); return 0
    if waited and _failed_just_now(v):
        raise Stop(EXIT_OFF, f'{v.label()}: outra tentativa desta instancia acabou de terminar sem conectar; '
                             f'nao tentei de novo (o servidor pode travar a conta), confira com status')
    _mark_failed(v, False)          # from here on this is the attempt: a stale mark is not an answer for a second `up`
    program = _which(OPENCONNECT)
    if not program:
        raise Stop(EXIT_PROGRAM, f'{v.label()}: falta o openconnect neste computador (sudo apt install openconnect)')
    root = asroot(v)                # exit 12 here (root "wsl" without its distro) comes before any code is asked
    otp = read_otp(v, a)
    if v.otp == 'always' and not otp: return need_otp(v)       # the server always asks: no attempt without the code
    code, out = _run(root + ['true'])       # before the vault: a delivery is not spent on a computer without root
    if code != 0:
        raise Stop(EXIT_PROGRAM, f'{v.label()}: nao consegui rodar como root ({root[0]}): ' + ' | '.join(scrub(out, []))[:300])
    user, password = credentials(v, a.task)
    argv = [program, f'--protocol={v.c.get("protocol") or "anyconnect"}', f'--user={user}', '--passwd-on-stdin', '--non-inter',
            f'--interface={v.iface}']
    if v.c.get('servercert'): argv += ['--servercert', v.c['servercert']]
    script = _which(VPNC_SCRIPTS)
    if script: argv += [f'--script={script}']
    argv.append(v.c['server'])
    secrets = [password, otp or '', user, f'{user}:{password}']        # the pair: what a Basic header carries in base64
    since, guard = None, _Guard()
    before = {s: signal.signal(s, guard) for s in SIGNALS}      # SIGTERM, SIGHUP, SIGINT: the password file goes first
    try:
        try:
            try:
                guard.armed = True
                if guard.signum is not None: raise _Signalled(guard.signum)    # it came before the block was armed
                _run(root + ['systemctl', 'stop', v.unit]); _run(root + ['systemctl', 'reset-failed', v.unit])
                since = _now()              # the log read below is the one of this attempt, never of an earlier one
                code, out = write_infile(v, root, (password + '\n' + (otp + '\n' if otp else '')).encode('utf-8', 'surrogateescape'),
                                         guard)
                guard.arm()                 # a signal kept while the child that writes was collected
                if code != 0:
                    raise Stop(EXIT_PROGRAM, f'{v.label()}: nao consegui gravar como root ({root[0]}): ' + ' | '.join(scrub(out, secrets))[:300])
                code, out = _run(root + ['systemd-run', '--quiet', f'--unit={v.unit}', '--collect', '-p',
                                         f'StandardInput=file:{v.infile}'] + argv)
                if code != 0:
                    raise Stop(EXIT_PROGRAM, f'{v.label()}: o systemd-run nao subiu a unit {v.unit}: ' + ' | '.join(scrub(out, secrets))[:300])
                waited = gone = 0
                while not connected(v) and waited < v.wait_s:
                    gone = gone + 1 if _unit_gone(v.unit) else 0
                    if gone >= DEAD_PROBES: break           # openconnect already ended: nothing left to wait for
                    _sleep(1); waited += 1
            finally:
                guard.armed = False         # from here on a signal is only kept (the handler disarms itself when it raises)
        except _Signalled:
            pass
    finally:
        for s in SIGNALS: signal.signal(s, signal.SIG_IGN)     # the rm is a child: a Ctrl-C of the terminal reaches it too
        removed = remove_infile(v, root)
        if guard.stray:
            removed = False
            say(f'{v.label()}: ATENCAO: a gravacao do arquivo da senha ({v.infile}) nao terminou sozinha. Ele '
                f'pode reaparecer: avise a pessoa para conferir e apagar como root (rm -f {v.infile})')
        for s, old in before.items(): signal.signal(s, old)
    if guard.signum is not None:
        try: on = connected(v)          # once, as `status` does (its commands have their time limit); no new `up`
        except Exception: on = None
        say(f'{v.label()}: interrompido por sinal' + ('; o arquivo da senha foi apagado' if removed else '') + '; '
            + {True: 'a VPN ficou conectada', False: 'a VPN nao ficou conectada',
               None: 'nao deu para conferir se ficou conectada'}[on])
        return 128 + guard.signum
    if connected(v):
        print(f'{v.label()}: conectada'); return 0
    _code, log = _run(root + ['journalctl', '-u', v.unit, f'--since=@{since}', '-n', str(LOG_LINES), '--no-pager', '-o', 'cat'])
    _run(root + ['systemctl', 'stop', v.unit]); _run(root + ['systemctl', 'reset-failed', v.unit])
    if not (not otp and v.otp == 'on_challenge' and re.search(v.c.get('challenge') or CHALLENGE, log, re.I)):
        _mark_failed(v, True)       # a real attempt that did not connect (not the server asking for the code)
    if not otp and v.otp == 'on_challenge' and re.search(v.c.get('challenge') or CHALLENGE, log, re.I):
        return need_otp(v)
    print(f'{v.label()}: nao conectou' + (' (com o codigo 2FA: nao tente de novo sozinho, avise a pessoa)' if otp
                                          else ' (nao repita: avise a pessoa com as linhas abaixo)') + '. Ultimas linhas do log:')
    for line in scrub(log, secrets)[-LOG_SHOWN:]: print('  ' + line)
    return EXIT_PERSON if otp else EXIT_OFF


def up_manual(v, _a):
    if connected(v):
        print(f'{v.label()}: ja conectada'); return 0
    if v.c.get('up'):
        code, _out = _run(v.c['up'])
        if code == 127: raise Stop(EXIT_PROGRAM, f'{v.label()}: {os.path.basename(v.c["up"][0])} nao existe neste computador')
        waited = 0
        while not connected(v) and waited < v.wait_s:
            _sleep(1); waited += 1
        if connected(v):
            print(f'{v.label()}: conectada'); return 0
    client = v.c.get('client') or 'o cliente de VPN'
    print(f'{v.label()}: precisa da pessoa: ' + (v.c.get('ask') or f'ligar {client} neste computador')
          + f'. Avise pelo Planou e, depois da resposta, confira com `vpn --agent {v.name} status`.')
    return EXIT_PERSON


def cmd_up(v, a):
    with up_lock(v) as waited:
        return up_openconnect(v, a, waited) if v.kind == 'openconnect' else up_manual(v, a)


# ---------------------------------------------------------------- down

def cmd_down(v, _a):
    if v.kind == 'openconnect':
        root = asroot(v)
        _run(root + ['systemctl', 'stop', v.unit]); _run(root + ['systemctl', 'reset-failed', v.unit])
        remove_infile(v, root)
    elif v.c.get('down'):
        _run(v.c['down'])
    else:
        print(f'{v.label()}: desligar e com a pessoa ({v.c.get("client") or "cliente proprio"})'); return EXIT_PERSON
    on = connected(v)
    print(f'{v.label()}: {"ainda conectada" if on else "desconectada"}')
    return EXIT_OFF if on else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='vpn', description='a VPN da empresa de uma instancia: status, up, down')
    ap.add_argument('--agent', help='a instancia (padrao: TEAM_AGENT)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status', help='conectada ou nao')
    u = sub.add_parser('up', help='conecta; exit 10 quando o servidor pede o codigo 2FA')
    u.add_argument('--otp-stdin', action='store_true', help='le o codigo 2FA da entrada padrao')
    u.add_argument('--task', help='a tarefa das entregas do cofre (padrao: a tarefa em andamento)')
    sub.add_parser('down', help='desconecta (so a pedido)')
    a = ap.parse_args(argv)
    try:
        v = load(a.agent)
        return {'status': cmd_status, 'up': cmd_up, 'down': cmd_down}[a.cmd](v, a)
    except Stop as e:
        say(e.message)
        return e.code
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())

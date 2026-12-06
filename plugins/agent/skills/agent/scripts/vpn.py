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
  vpn [--agent NOME] down                      disconnects; only by hand, never by itself (another worker may be using it)

The instance declares its VPN in the "vpn" object of its config.json (edited on the machine only):

  kind "openconnect": the VPN runs here, by openconnect, as a transient systemd unit that outlives this command
    server        host[:port] of the gateway
    protocol      openconnect's --protocol (default anyconnect)
    servercert    pin of the server certificate (openconnect's --servercert), when the server sends no full chain
    credentials   {"user": "<credencial>", "password": "<credencial>"}: id, slug or name on Planou's vault
    fallback_env  a local env file (0600) with the user and the password, used while the vault has no such credential
    fallback_keys {"user": "VPN_USER", "password": "VPN_PASS"}: the names in that file (these are the defaults)
    otp           "never" (default), "always" (the server always asks: no attempt without the code) or "on_challenge"
                  (tries with the password; when the log matches `challenge`, exit 10)
    challenge     regex of what openconnect logs when the server asks for a code (otp "on_challenge")
    interface     the tunnel interface, given to openconnect (default: vpn-<8 hex digits of the instance name>, one per
                  instance, so the VPN of one company is never taken for the VPN of another)
    unit          the systemd unit (default agent-vpn-<instance>); connected = the interface exists and the unit is active
    root          "wsl" (wsl.exe -u root, the default under WSL) or "sudo" (sudo -n, the default elsewhere)
    wait_s        how long to wait for the interface (default 25)
  kind "manual": the client belongs to the person (a ZTNA or a VPN client on Windows); this command only looks
    status        the command (a list, no shell) that tells the state; its output is never printed
    connected     regex that the output of `status` matches when connected
    up, down      optional commands (lists) that turn it on and off without the person
    ask           what to ask the person when it is off (one line: which client to turn on, where to log in)
  client          the name of the program the VPN needs (for the person and for the restore check)

The password goes from memory to a root-only file on /run that the unit reads and that is removed as soon as the
tunnel is up or failed, also when this command is stopped by a signal; the code goes the same way. Neither goes to an
argument, this command's output, a log or Planou. What the server logs on a failure is printed without the lines
that name a password, a token or a cookie and with the user and the password masked.

Exit: 0 connected (status, up) or disconnected (down); 1 not connected; 2 usage or config; 10 the server needs the 2FA
code; 11 the person has to act (manual client, or a refused code); 12 a program is missing or root is not available;
13 no credential (neither on the vault nor in the local file) or a credential with a line break or a null byte in it;
129 or 143 stopped by SIGHUP or SIGTERM (the password file is removed first).
"""
import argparse, getpass, hashlib, json, os, re, shutil, signal, stat, subprocess, sys, time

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
LOG_LINES, LOG_SHOWN = 40, 15
SIGNALS = (signal.SIGTERM, signal.SIGHUP)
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


def _iface_up(name): return os.path.isdir(os.path.join('/sys/class/net', name))


def _unit_active(unit):
    """The systemd unit is running (no root needed to ask)."""
    return _run(['systemctl', 'is-active', '--quiet', unit])[0] == 0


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
    if mode == 'wsl': return ['wsl.exe', '-d', os.environ.get('WSL_DISTRO_NAME') or 'Ubuntu', '-u', 'root', '-e']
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
                key, sep, val = line.rstrip('\n').partition('=')
                for k in wanted:
                    if sep and key.strip() == names[k]:
                        out[k] = val.strip().strip('"\'') if k == 'user' else val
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


def scrub(text, secrets):
    """The log of a failed connection without the lines that name a secret and with the values masked."""
    out = []
    for line in text.splitlines():
        if SENSITIVE.search(line): continue
        for s in secrets:
            if s and len(s) >= 3: line = line.replace(s, '[oculto]')
        out.append(line)
    return out


class _Signalled(Exception):
    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


def _raise_signal(signum, _frame): raise _Signalled(signum)


def up_openconnect(v, a):
    if connected(v):
        print(f'{v.label()}: ja conectada'); return 0
    program = _which(OPENCONNECT)
    if not program:
        raise Stop(EXIT_PROGRAM, f'{v.label()}: falta o openconnect neste computador (sudo apt install openconnect)')
    otp = read_otp(v, a)
    if v.otp == 'always' and not otp: return need_otp(v)       # the server always asks: no attempt without the code
    root = asroot(v)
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
    secrets = [password, otp or '']
    since, stopped = None, None
    before = {s: signal.signal(s, _raise_signal) for s in SIGNALS}     # SIGTERM, SIGHUP: the password file goes first
    try:
        try:
            _run(root + ['systemctl', 'stop', v.unit]); _run(root + ['systemctl', 'reset-failed', v.unit])
            since = _now()                  # the log read below is the one of this attempt, never of an earlier one
            code, out = _run(root + ['sh', '-c', 'umask 077; cat > "$1"', 'sh', v.infile],
                             input=(password + '\n' + (otp + '\n' if otp else '')).encode('utf-8', 'surrogateescape'))
            if code != 0:
                raise Stop(EXIT_PROGRAM, f'{v.label()}: nao consegui gravar como root ({root[0]}): ' + ' | '.join(scrub(out, secrets))[:300])
            code, out = _run(root + ['systemd-run', '--quiet', f'--unit={v.unit}', '--collect', '-p',
                                     f'StandardInput=file:{v.infile}'] + argv)
            if code != 0:
                raise Stop(EXIT_PROGRAM, f'{v.label()}: o systemd-run nao subiu a unit {v.unit}: ' + ' | '.join(scrub(out, secrets))[:300])
            waited = 0
            while not connected(v) and waited < v.wait_s:
                _sleep(1); waited += 1
        except _Signalled as e:
            stopped = e.signum
        finally:
            for s in SIGNALS: signal.signal(s, signal.SIG_IGN)         # nothing stops the removal
            _run(root + ['rm', '-f', v.infile])
    finally:
        for s, old in before.items(): signal.signal(s, old)
    if stopped is not None:
        say(f'{v.label()}: interrompido por sinal; o arquivo da senha foi apagado')
        return 128 + stopped
    if connected(v):
        print(f'{v.label()}: conectada'); return 0
    _code, log = _run(root + ['journalctl', '-u', v.unit, f'--since=@{since}', '-n', str(LOG_LINES), '--no-pager', '-o', 'cat'])
    _run(root + ['systemctl', 'stop', v.unit]); _run(root + ['systemctl', 'reset-failed', v.unit])
    if not otp and v.otp == 'on_challenge' and re.search(v.c.get('challenge') or CHALLENGE, log, re.I):
        return need_otp(v)
    print(f'{v.label()}: nao conectou' + (' (com o codigo 2FA: nao tente de novo sozinho, avise a pessoa)' if otp
                                          else ' (nao repita: avise a pessoa com as linhas abaixo)') + '. Ultimas linhas do log:')
    for line in scrub(log, secrets + [user])[-LOG_SHOWN:]: print('  ' + line)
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


def cmd_up(v, a): return (up_openconnect if v.kind == 'openconnect' else up_manual)(v, a)


# ---------------------------------------------------------------- down

def cmd_down(v, _a):
    if v.kind == 'openconnect':
        root = asroot(v)
        _run(root + ['systemctl', 'stop', v.unit]); _run(root + ['systemctl', 'reset-failed', v.unit])
        _run(root + ['rm', '-f', v.infile])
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

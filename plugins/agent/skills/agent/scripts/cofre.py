#!/usr/bin/env python3
"""cofre: the employee's side of Planou's credential vault (PLN1253; Planou's PLN1236, README "Cofre de credenciais").

  cofre [--agent NOME] key                     makes the vault key pair when the instance has none (secrets/cofre.key,
                                               0600) and registers its public key on Planou (vault:key scope); the same
                                               key again changes nothing. Prints the fingerprint, the one the
                                               employee's page shows. The provisioner does the same by itself.
                                               A key that replaces another one on Planou (an instance
                                               restored without its key, PLN1280) drops the accesses: the names
                                               that fell are listed and an alert on Planou tells the person where
                                               to give them again (watch_core/vault_rekey.py).
  cofre [--agent NOME] fingerprint             the local fingerprint, no network
  cofre [--agent NOME] list                    what this employee may use (names, never a value)
  cofre [--agent NOME] run [--task PID] --env NOME=<credencial> [--env ...] -- <comando> [args...]
                                               one delivery per credential (registered on Planou, with the task: --task,
                                               else the task in progress), opened in memory, put in the environment of
                                               the command, and every value delivered masked in its stdout and stderr
                                               before they come back. The command runs without a shell; a shell, an
                                               interpreter, env, printenv, a wrapper that runs another command, find
                                               -exec, git -c alias.*, an argument in /proc are refused: a deny list
                                               against a slip of the agent, not a sandbox. A value shorter than
                                               MASK_MIN is not masked (a warning says so). Nothing is cached on disk.
  cofre [--agent NOME] importar [--dry-run]   the credentials spread over this computer (secrets/*.env of every
                                               instance, ~/.git-credentials, gh) to the inbox of the vault (PLN1270,
                                               watch_core/vault_import.py): each value sealed for the inbox public key,
                                               names and places only on the screen; --dry-run lists without any call.
                                               Needs the vault:inbox scope; nothing is deleted on this computer.
  cofre [--agent NOME] git-credential [--username U] <credencial> [get|store|erase]
                                               git credential helper: `get` answers only to git's own transport
                                               (git-remote-http(s) of `git --exec-path`), never to a command run by
                                               hand nor to `git credential fill`, nor with git's curl trace unredacted
                                               (GIT_TRACE_REDACT=0 with GIT_TRACE_CURL or GIT_CURL_VERBOSE); store and
                                               erase write nothing. It answers any remote git asks for: set it on the
                                               per-host key (credential.<url>.helper, never the generic one), after an
                                               empty helper ('') that drops the others (git hands the
                                               password to every helper of the list in `store`).

<credencial> is the id, the slug or the name shown on Planou. The instance is --agent, else TEAM_AGENT (the `team`
launcher and the employee window export it). Planou's address is "planou.base_url" of ~/.config/watch-core/config.json;
the agent key is secrets/planou.env of the instance.

The value of a credential never goes to this command's own output, a log, a file, an argument or Planou (cofre
never writes it; the command it runs can).
Exit: the command's own code (run); 2 usage or refused command; 3 Planou refused (no access, no key, unknown: 404;
missing scope: 403); 4 libsodium, the key pair or a delivery that did not open; 5 network.
"""
import argparse, bisect, os, re, shutil, signal, socket, string, subprocess, sys, threading, uuid, base64

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS not in sys.path: sys.path.insert(0, SCRIPTS)
from watch_core import config as wc     # noqa: E402
from watch_core import vault            # noqa: E402
from watch_core import vault_import     # noqa: E402
from watch_core import vault_rekey      # noqa: E402

NAME_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,60}')
ENV_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
SLUG_RE = re.compile(r'[a-z0-9][a-z0-9-]*')
# design 6: never with a shell, an interpreter, env or printenv; the wrappers that run another command are refused too
REFUSED = re.compile(r'(sh|bash|zsh|dash|ksh|mksh|ash|fish|csh|tcsh|busybox|env|printenv|python[0-9.]*|pypy[0-9.]*|'
                     r'node|nodejs|deno|bun|perl[0-9.]*|ruby[0-9.]*|irb|php[0-9.]*|lua[0-9.]*|luajit|tclsh[0-9.]*|wish|'
                     r'expect|rscript|osascript|pwsh|powershell|cmd|cmd\.exe|awk|gawk|mawk|nawk|xargs|sudo|doas|su|nohup|'
                     r'setsid|nice|ionice|timeout|time|stdbuf|strace|ltrace|gdb|script|watch|cofre|cofre\.py)')
# the wrappers that run the command they are given (namespaces, other users, locks, make's recipes)
REFUSED_WRAPPERS = re.compile(r'(flock|unshare|chroot|nsenter|runuser|setpriv|chrt|taskset|prlimit|systemd-run|make|gmake|'
                              r'bmake|pmake)')
# the environment of a process read as a file (xxd /proc/self/environ): hex, reversed or cut, the mask would miss it
ENVIRON_RE = re.compile(r'/proc/.*environ|environ.*/proc/', re.I)
FIND_EXEC = {'-exec', '-execdir', '-ok', '-okdir'}
FD_EXEC = {'-x', '-X', '--exec', '--exec-batch'}
GIT_ALIAS_RE = re.compile(r'^(-c\s*|--config-env=)alias\.', re.I)
MASK_MIN = 4             # a shorter value is not masked: "ab" would turn every "tab" into t[cofre:x] and show where it is
EXIT_USAGE, EXIT_REFUSED, EXIT_CRYPTO, EXIT_NETWORK = 2, 3, 4, 5


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def say(msg): print(f'cofre: {msg}', file=sys.stderr)


# ---------------------------------------------------------------- the instance

class Instance:
    def __init__(self, name):
        name = name or os.environ.get('TEAM_AGENT') or ''
        if not NAME_RE.fullmatch(name):
            raise Stop(EXIT_USAGE, 'qual funcionario? use --agent <nome> (ou rode dentro da sessao dele, com TEAM_AGENT)')
        self.name, self.root = name, wc.agent_root(name)
        if not os.path.isdir(self.root): raise Stop(EXIT_USAGE, f'instancia {name} nao existe neste computador')

    def agent_key(self):
        try:
            with open(os.path.join(self.root, 'secrets', 'planou.env')) as f:
                for line in f:
                    if line.strip().startswith('PLANOU_AGENT_KEY='):
                        return line.split('=', 1)[1].strip().strip('"\'') or None
        except OSError:
            return None
        return None

    def client(self):
        try:
            from watch_core import planou
            ua = planou.user_agent()
        except Exception:
            ua = 'planou-agent/cofre'
        try:
            return vault.Client(wc.get('planou.base_url'), self.agent_key(), user_agent=ua)
        except vault.VaultError as e:
            raise Stop(EXIT_USAGE, e.message) from None

    def current_task(self):
        try:
            from watch_core import planou
            planou.configure(self.name, self.root)
            return planou.current_task()
        except Exception:
            return None

    def keys(self):
        try:
            have = vault.load(self.root)
        except vault.SodiumMissing as e:
            raise Stop(EXIT_CRYPTO, str(e)) from None
        except (vault.OpenError, OSError) as e:
            raise Stop(EXIT_CRYPTO, str(e)) from None
        if not have: raise Stop(EXIT_CRYPTO, f'{self.name} ainda nao tem chave do cofre: rode `cofre --agent {self.name} key`')
        return have


def refused(e):
    """A VaultError as the exit and the line to show (never anything of a value: Planou's answers carry none)."""
    if e.status == 0: return Stop(EXIT_NETWORK, e.message)
    if e.status == 404:
        return Stop(EXIT_REFUSED, 'o Planou recusou (404): a credencial nao existe, nao foi dada a este funcionario ou a chave '
                                  'do cofre dele nao esta registrada (`cofre key`)')
    if e.status == 403 and e.code == 'forbidden_scope':
        return Stop(EXIT_REFUSED, f'a chave do agente nao tem o escopo: {e.message}')
    return Stop(EXIT_REFUSED, f'o Planou respondeu {e.status} ({e.code}): {e.message}')


def host(): return socket.gethostname()[:255]


# ---------------------------------------------------------------- key, fingerprint, list

def link_command(target=None):
    """~/.local/bin/cofre -> this script, when nothing else has the name (a link of ours, even dangling, is replaced)."""
    target = target or os.path.join(SCRIPTS, 'cofre.py')
    link = os.path.join(os.path.expanduser('~'), '.local', 'bin', 'cofre')
    try:
        if os.path.lexists(link):
            if not os.path.islink(link) or os.path.basename(os.readlink(link)) != 'cofre.py': return None
            if os.readlink(link) == target: return link
        os.makedirs(os.path.dirname(link), exist_ok=True)
        tmp = f'{link}.{os.getpid()}.tmp'
        os.symlink(target, tmp)
        os.replace(tmp, link)
        return link
    except OSError:
        return None


def cmd_key(inst, _a):
    try:
        res = vault_rekey.register(inst.root, inst.client(), host(), inst.name)
    except vault.SodiumMissing as e:
        raise Stop(EXIT_CRYPTO, str(e)) from None
    except vault.VaultError as e:
        if e.status == 403 and e.code == 'forbidden_scope':
            raise Stop(EXIT_REFUSED, 'esta chave do agente nao registra a chave do cofre (falta o escopo vault:key): gere uma '
                                     'chave nova pela tela Time (Gerar chave nova) ou rode o connect-agent.sh de novo') from None
        raise refused(e) from None
    except (vault.OpenError, OSError) as e:
        raise Stop(EXIT_CRYPTO, str(e)) from None
    fp = res['local_fingerprint']
    if not res['matches']:
        raise Stop(EXIT_CRYPTO, f'a impressao digital do Planou ({res.get("fingerprint")}) difere da local ({fp}): nao use o cofre '
                                f'e avise a pessoa')
    print(f'{inst.name}: chave do cofre {"registrada" if res.get("created") else "ja registrada"} no Planou'
          f'{" (par novo, " + vault.key_path(inst.root) + ")" if res["created_key"] else ""}')
    print(f'impressao digital: {fp}  (confira com a ficha do funcionario no Planou)')
    for line in vault_rekey.lines(res, inst.name): print(line)
    link_command()
    return 0


def cmd_fingerprint(inst, _a):
    pk, _ = inst.keys()
    print(vault.fingerprint(pk))
    return 0


def cmd_list(inst, _a):
    pk, _ = inst.keys()
    try:
        body = inst.client().credentials()
    except vault.VaultError as e:
        raise refused(e) from None
    local, key = vault.fingerprint(pk), body.get('key') or {}
    print(f'chave local: {local}; no Planou: {key.get("fingerprint") or "nao registrada"}'
          + ('' if not key or key.get('fingerprint') == local else '  (DIFERENTE: rode `cofre key`)'))
    creds = body.get('credentials') or []
    if not creds: print('nenhuma credencial dada a este funcionario')
    for c in creds:
        extra = f' ({c["env_var"]})' if c.get('env_var') else ''
        print(f'  {c.get("slug")}  {c.get("name")}{extra}  [{c.get("kind")}]' + ('  trocar o valor' if c.get('needs_rotation') else ''))
    return 0


# ---------------------------------------------------------------- deliveries

def _is_direct(ref):
    try:
        uuid.UUID(ref); return True
    except ValueError:
        return bool(SLUG_RE.fullmatch(ref))


def _by_name(client, ref):
    try:
        creds = client.credentials().get('credentials') or []
    except vault.VaultError as e:
        raise refused(e) from None
    want = ref.strip().casefold()
    hits = [c for c in creds if str(c.get('name') or '').strip().casefold() == want or str(c.get('slug') or '') == ref]
    if len(hits) > 1: raise Stop(EXIT_USAGE, f'mais de uma credencial com o nome {ref!r}: use o slug')
    return hits[0].get('id') if hits else None


def _same_credential(d, asked):
    """The delivery is of the credential asked in that call (its id, or its slug), not another one of this employee
    that a server swapped in (the ids in the envelope are only checked against the answer itself)."""
    try: want = uuid.UUID(str(asked))
    except ValueError: return str(d.get('slug') or '') == asked
    try: return uuid.UUID(str(d.get('credential_id'))) == want
    except ValueError: return False


def deliver(inst, client, ref, task, keys):
    """(delivery without the secret fields, the value as bytes) for an id, a slug or a name."""
    target = ref if _is_direct(ref) else _by_name(client, ref)
    if not target: raise Stop(EXIT_REFUSED, f'nenhuma credencial {ref!r} dada a este funcionario (`cofre list`)')
    try:
        d, asked = client.deliver(target, task, host()), target
    except vault.VaultError as e:
        if e.status != 404 or target != ref: raise refused(e) from None
        other = _by_name(client, ref)               # a name that looks like a slug
        if not other or other == ref: raise refused(e) from None
        try: d, asked = client.deliver(other, task, host()), other
        except vault.VaultError as e2: raise refused(e2) from None
    if not _same_credential(d, asked):
        raise Stop(EXIT_CRYPTO, f'o Planou entregou outra credencial no lugar de {ref!r}: nao uso')
    try:
        value = vault.open_delivery(d, keys[0], keys[1])
    except vault.SodiumMissing as e:
        raise Stop(EXIT_CRYPTO, str(e)) from None
    except vault.OpenError as e:
        raise Stop(EXIT_CRYPTO, f'a entrega de {ref!r} nao abriu ({e}); a chave do cofre mudou? rode `cofre key`') from None
    meta = {k: d.get(k) for k in ('slug', 'name', 'kind', 'env_var', 'credential_id')}
    for k in ('ciphertext', 'envelope', 'nonce'): d.pop(k, None)
    return meta, value


class Masker:
    """Replaces every secret in a byte stream, also one split between two chunks: the tail that may still begin a
    secret is held until the next chunk (or the end)."""
    HEAD = 8

    def __init__(self, pairs):
        pats = {}
        for secret, repl in pairs:
            if secret: pats.setdefault(bytes(secret), repl)
        self.repl = pats
        self.sorted = sorted(pats)
        self.heads = {p[:k] for p in pats for k in range(1, min(len(p), self.HEAD + 1))}
        self.rx = re.compile(b'|'.join(re.escape(p) for p in sorted(pats, key=len, reverse=True))) if pats else None
        self.longest = max((len(p) for p in pats), default=0)
        self.buf = b''

    def _hold(self, buf):
        """The length of the longest tail of buf that is the proper beginning of a secret. Most positions fall at the
        lookup of their first bytes; in sorted order the secrets that go on from a tail come right after it, so one
        comparison answers for all of them (a .env of 21 KB makes some 400 patterns, up to 60 KB each)."""
        n, heads, head = len(buf), self.heads, self.HEAD
        for i in range(max(0, n - self.longest + 1), n):
            if buf[i:i + head] in heads:
                tail = buf[i:]
                j = bisect.bisect_right(self.sorted, tail)
                if j < len(self.sorted) and self.sorted[j].startswith(tail): return n - i
        return 0

    def feed(self, data):
        if not self.rx: return data
        buf = self.buf + data
        cut = len(buf) - self._hold(buf)
        out, pos = [], 0
        for m in self.rx.finditer(buf):
            if m.start() >= cut: break
            out += [buf[pos:m.start()], self.repl[m.group()]]
            pos = m.end()
        upto = max(cut, pos)
        out.append(buf[pos:upto])
        self.buf = buf[upto:]
        return b''.join(out)

    def flush(self):
        if not self.rx: return b''
        rest, self.buf = self.buf, b''
        return self.rx.sub(lambda m: self.repl[m.group()], rest)


# What the common URL encoders leave as is besides letters and digits (each also writes the hex in upper or lower case
# and the space as %20 or +): Python quote(safe='') and .NET Uri.EscapeDataString, php rawurlencode ('-_.~'), Python
# quote() with its default '/', php urlencode and .NET UrlEncode and WebUtility ('-_.' + '!*()' for .NET), Java
# URLEncoder ('-_.*'), JavaScript encodeURIComponent. The '+' of a value is never left as is: it is always %2B.
URL_KEEP = ('', '-_.', '-_.~', '-_.~/', '-_.*', '-_.!*()', "-_.!~*'()")


def url_forms(text):
    """The URL encodings of a text as the common encoders write them (a small fixed set, see URL_KEEP)."""
    data, forms = text.encode('utf-8', 'replace'), set()
    for keep in URL_KEEP:
        safe = (string.ascii_letters + string.digits + keep).encode()
        for hexa in ('%{:02X}', '%{:02x}'):
            for space in (hexa.format(32), '+'):
                forms.add(''.join(chr(b) if b in safe else space if b == 32 else hexa.format(b) for b in data).encode())
    return forms


def mask_pairs(slug, value):
    """The forms of a value to mask: as is, without the trailing newline, each line of 8 or more of a multi-line value
    (a .env file, an SSH key), and from 6 bytes its base64 and its URL encodings (url_forms: upper and lower case hex,
    space as %20 or +, what each common encoder leaves as is; of the whole value only: not user:token inside a Basic
    header, not "Bearer <token>"). Nothing for a value shorter than MASK_MIN, nor any form shorter than it: masking
    "ab" everywhere would break the output and show where the value is."""
    if len(value.rstrip(b'\r\n')) < MASK_MIN: return []
    repl = f'[cofre:{slug}]'.encode()
    forms = {value, value.rstrip(b'\r\n')}
    text = value.decode('utf-8', 'replace')
    if '\n' in text.strip():
        forms.update(l.strip().encode() for l in text.splitlines() if len(l.strip()) >= 8)
    if len(value) >= 6:
        forms.add(base64.b64encode(value)); forms.add(base64.b64encode(value.rstrip(b'\r\n')))
        for t in {text, text.rstrip('\r\n')}:
            forms.update(url_forms(t) - {t.encode()})
    return [(f, repl) for f in forms if len(f) >= MASK_MIN]


def _names(argv0):
    names = {os.path.basename(argv0).lower()}
    found = shutil.which(argv0)
    if found: names.add(os.path.basename(os.path.realpath(found)).lower())
    return names


def refused_command(argv0):
    return any(REFUSED.fullmatch(n) or REFUSED_WRAPPERS.fullmatch(n) for n in _names(argv0))


def _git_alias(args):
    """git -c alias.x='!cmd' (also -calias., --config-env=alias.): an alias that starts with ! runs a shell."""
    for i, x in enumerate(args):
        if GIT_ALIAS_RE.match(x): return True
        if x in ('-c', '--config-env') and i + 1 < len(args) and args[i + 1].lower().startswith('alias.'): return True
    return False


def _in_proc(arg):
    """An argument in /proc (the whole of it, or the value after '='), or one naming a process environment."""
    if ENVIRON_RE.search(arg): return True
    for x in (arg, arg.partition('=')[2]):
        x = os.path.normpath(re.sub('/+', '/', x)) if x.startswith('/') else ''
        if x == '/proc' or x.startswith('/proc/'): return True
    return False


def refusal(argv, cwd=None):
    """Why the command is refused, or None. A deny list against a slip of the agent (the direct forms), not a sandbox: a
    program that runs another one by a path of its own (sed 'e', ssh, npm run, an alias in a git config file...) passes."""
    names, args = _names(argv[0]), argv[1:]
    if refused_command(argv[0]):
        return (f'{os.path.basename(argv[0])}: o cofre nao roda shell, interpretador, env, printenv nem um comando que roda '
                f'outro; chame a ferramenta direto (ex.: cofre run --env GH_TOKEN=x -- gh ...)')
    if ('find' in names and FIND_EXEC & set(args)) or (names & {'fd', 'fdfind'} and FD_EXEC & {a.split('=')[0] for a in args}):
        return 'find/fd com -exec ou -ok roda outro comando: o cofre nao roda'
    if 'git' in names and _git_alias(args):
        return 'git -c alias.*: um alias com ! roda um shell; o cofre nao roda'
    cwd = os.path.realpath(cwd or os.getcwd())
    if any(_in_proc(x) for x in args) or cwd == '/proc' or cwd.startswith('/proc/'):
        return ('o cofre nao roda um comando que le /proc (o ambiente de um processo, /proc/self/environ): a saida viria '
                'codificada e a mascara nao a pega')
    return None


def pump(src, dst, masker):
    try:
        while True:
            chunk = os.read(src, 65536)
            if not chunk: break
            out = masker.feed(chunk)
            if out: dst.write(out); dst.flush()
        tail = masker.flush()
        if tail: dst.write(tail); dst.flush()
    except (OSError, ValueError):
        pass
    finally:
        try: os.close(src)
        except OSError: pass


def cmd_run(inst, a):
    argv = list(a.command or [])
    if argv and argv[0] == '--': argv = argv[1:]
    if not argv: raise Stop(EXIT_USAGE, 'falta o comando depois de --')
    if not a.env: raise Stop(EXIT_USAGE, 'falta --env NOME=<credencial>')
    why = refusal(argv)
    if why: raise Stop(EXIT_USAGE, why)
    wanted = []
    for item in a.env:
        name, sep, ref = item.partition('=')
        if not sep or not ENV_RE.fullmatch(name) or not ref.strip():
            raise Stop(EXIT_USAGE, f'--env {name or item}: use NOME=<credencial> (id, slug ou nome)')
        wanted.append((name, ref.strip()))
    keys = inst.keys()
    client = inst.client()
    task = a.task or inst.current_task()
    env, pairs = dict(os.environ), []
    for name, ref in wanted:
        meta, value = deliver(inst, client, ref, task, keys)
        if b'\x00' in value: raise Stop(EXIT_CRYPTO, f'{ref}: o valor tem um byte nulo e nao cabe numa variavel de ambiente')
        env[name] = value.decode('utf-8', 'surrogateescape')
        forms = mask_pairs(meta.get('slug') or ref, value)
        if not forms: say(f'--env {name}: o valor tem menos de {MASK_MIN} caracteres e nao e mascarado na saida')
        pairs += forms
        del value
    masker_out, masker_err = Masker(pairs), Masker(pairs)
    del pairs
    try:
        child = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True)
    except OSError as e:
        raise Stop(127, f'{argv[0]}: {e.strerror or "nao executou"}') from None
    env.clear()
    fwd = lambda sig, _f: child.poll() is None and child.send_signal(sig)   # noqa: E731
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        try: signal.signal(s, fwd)
        except (ValueError, OSError): pass
    threads = [threading.Thread(target=pump, args=(os.dup(child.stdout.fileno()), sys.stdout.buffer, masker_out), daemon=True),
               threading.Thread(target=pump, args=(os.dup(child.stderr.fileno()), sys.stderr.buffer, masker_err), daemon=True)]
    child.stdout.close(); child.stderr.close()
    for t in threads: t.start()
    code = child.wait()
    for t in threads: t.join()
    return 128 - code if code < 0 else code


# ---------------------------------------------------------------- git credential helper

def _proc(pid):
    """(parent pid, argv, real path of the executable) of a process, or None."""
    try:
        with open(f'/proc/{pid}/stat') as f: stat = f.read()
        ppid = int(stat[stat.rindex(')') + 2:].split()[1])
        with open(f'/proc/{pid}/cmdline', 'rb') as f: argv = [x.decode('utf-8', 'replace') for x in f.read().split(b'\0') if x]
        try: exe = os.path.realpath(os.readlink(f'/proc/{pid}/exe'))
        except OSError: exe = ''
        return ppid, argv, exe
    except (OSError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(['ps', '-o', 'ppid=', '-o', 'args=', '-p', str(pid)], capture_output=True, text=True, timeout=5).stdout
        ppid, _, args = out.strip().partition(' ')
        return int(ppid), args.split(), ''
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _exec_path():
    try:
        out = subprocess.run(['git', '--exec-path'], capture_output=True, text=True, timeout=10).stdout.strip()
        return os.path.realpath(out) if out else None
    except (OSError, subprocess.SubprocessError):
        return None


def called_by_git_transport(levels=4):
    """True when one of the first ancestors is git's own remote helper (git-remote-http, git-remote-https...): the
    process that asks a credential helper during a fetch, clone or push. A shell, `git credential fill` or a git alias
    run by hand is not. On Linux the executable must sit in `git --exec-path` (a renamed copy of a shell elsewhere is
    not git); without /proc, the name is what is checked."""
    exec_path, pid = None, os.getppid()
    for _ in range(levels):
        info = _proc(pid)
        if not info: return False
        ppid, argv, exe = info
        name = os.path.basename(argv[0]) if argv else ''
        if exe:
            if os.path.basename(exe).startswith('git-remote-') or (name.startswith('git-remote-') and os.path.basename(exe) == 'git'):
                exec_path = exec_path or _exec_path()
                if exec_path and os.path.dirname(exe) == exec_path: return True
        elif name.startswith('git-remote-'):
            return True
        if ppid <= 1: return False
        pid = ppid
    return False


def _git_false(v):
    """git's false for a boolean variable: 0, false, no, off, an empty value or a number 0."""
    v = v.strip().lower()
    if v in ('', 'false', 'no', 'off'): return True
    try: return int(v) == 0
    except ValueError: return False


def curl_trace_unredacted(env=None):
    """git would print the Authorization header (base64 of user:password) in its curl trace: GIT_TRACE_CURL on (1, 2,
    true or a file path) with GIT_TRACE_REDACT off, or GIT_CURL_VERBOSE set at all (an older git hands it to libcurl,
    which never redacts)."""
    env = os.environ if env is None else env
    if (env.get('GIT_CURL_VERBOSE') or '').strip(): return True
    trace = (env.get('GIT_TRACE_CURL') or '').strip().lower()
    redact = env.get('GIT_TRACE_REDACT')
    return trace not in ('', '0', 'false') and redact is not None and _git_false(redact)


def cmd_git_credential(inst, a):
    op = (a.op or 'get').lower()
    asked = {}
    try:
        for line in sys.stdin:
            line = line.rstrip('\n')
            if not line: break
            k, _, v = line.partition('=')
            asked[k] = v
    except (OSError, ValueError):
        pass
    if op != 'get': return 0                         # store, erase and anything newer: nothing is written anywhere
    if curl_trace_unredacted():
        raise Stop(EXIT_USAGE, 'git-credential nao responde com o trace do curl sem redacao (GIT_TRACE_REDACT=0 com '
                               'GIT_TRACE_CURL, ou GIT_CURL_VERBOSE): o git mostraria o cabecalho com a senha')
    if not called_by_git_transport():
        raise Stop(EXIT_USAGE, 'git-credential so responde ao git durante um fetch, clone ou push (credential.helper); '
                               'nunca a um comando rodado a mao nem a `git credential fill`')
    keys = inst.keys()
    client = inst.client()
    meta, value = deliver(inst, client, a.credential, a.task or inst.current_task(), keys)
    if b'\n' in value.rstrip(b'\r\n') or b'\x00' in value:
        raise Stop(EXIT_CRYPTO, f'{a.credential}: o valor tem mais de uma linha e nao serve como senha do git')
    user = a.username or asked.get('username') or 'x-access-token'
    out = sys.stdout.buffer
    out.write(b'username=' + user.encode() + b'\npassword=' + value.rstrip(b'\r\n') + b'\n')
    out.flush()
    del value
    return 0


# ---------------------------------------------------------------- importar (PLN1270)

def cmd_importar(inst, a):
    """Lists what this computer keeps and, without --dry-run, sends each value sealed to the vault's inbox."""
    try:
        return _importar(inst, a)
    except Stop:
        raise
    except Exception as e:      # noqa: BLE001  the type only: a message could carry a piece of a file
        raise Stop(EXIT_USAGE, f'importar falhou ({type(e).__name__})') from None


def _importar(inst, a):
    vi = vault_import
    h = vi.host()
    sources, roots, notes = vi.discover()
    items, ignored = vi.group(sources)
    del sources
    code, stop = 0, None
    if not a.dry_run and items:
        box = digest_key = None
        try:
            box = vault.sodium()
            _pk, sk = inst.keys()
            digest_key = vault.inbox_digest_key(sk, box)
            del sk
        except vault.SodiumMissing as e:
            raise Stop(EXIT_CRYPTO, str(e)) from None
        try:
            vi.send(inst.client(), items, h, box=box, digest_key=digest_key, say=say)
        except vi.Stopped as e:
            stop = e
            code = EXIT_NETWORK if e.status == 0 else EXIT_REFUSED
    for it in items: it.value = None
    vi.report(items, ignored, notes, roots, h, a.dry_run)
    print()
    if stop: say(stop.message)
    vi.summary(items, a.dry_run)
    return code


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog='cofre', description='Cofre de credenciais do Planou, lado do funcionario.')
    ap.add_argument('--agent', help='a instancia (padrao: TEAM_AGENT)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('key', help='gera (se faltar) e registra a chave do cofre; mostra a impressao digital')
    sub.add_parser('fingerprint', help='a impressao digital local, sem rede')
    sub.add_parser('list', help='as credenciais dadas a este funcionario (so nomes)')
    r = sub.add_parser('run', help='roda um comando com credenciais no ambiente e a saida mascarada')
    r.add_argument('--env', action='append', default=[], metavar='NOME=<credencial>')
    r.add_argument('--task', help='a tarefa da entrega (padrao: a tarefa em andamento)')
    r.add_argument('command', nargs=argparse.REMAINDER)
    im = sub.add_parser('importar', help='manda as credenciais deste computador para a caixa de entrada do cofre')
    im.add_argument('--dry-run', action='store_true', help='so lista, sem chamar o Planou')
    g = sub.add_parser('git-credential', help='credential helper do git')
    g.add_argument('--username', help='usuario devolvido ao git (padrao: o que o git mandou, senao x-access-token)')
    g.add_argument('--task', help='a tarefa da entrega (padrao: a tarefa em andamento)')
    g.add_argument('credential')
    g.add_argument('op', nargs='?', default='get')
    a = ap.parse_args(argv)
    try:
        inst = Instance(a.agent)
        return {'key': cmd_key, 'fingerprint': cmd_fingerprint, 'list': cmd_list, 'run': cmd_run,
                'git-credential': cmd_git_credential, 'importar': cmd_importar}[a.cmd](inst, a)
    except Stop as e:
        say(e.message)
        return e.code
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())

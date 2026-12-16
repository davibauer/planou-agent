#!/usr/bin/env python3
"""`agent.py [<instance>] --receive`: the destination of the hosted move of an employee (PLN1381, delivery 3 of PLN1374).
The person asked "Levar para outro computador" on the employee's page and got a one-time code; this computer takes the
employee with it, through Planou's /v1/move (PLN1375), without the Drive and without typing a passphrase.

  agent.py [<inst>] --receive [--base-url URL] [--name NOME] [--bootstrap] [--cofre-chave-nova | --sem-cofre]
                              [--aguardar-runner]
  agent.py <inst> --receive --runner-ligado

The code comes from the environment (PLANOU_MOVE_CODE or PLANOU_JOIN_CODE, removed from the environment as soon as it is
read, so nothing started from here inherits it) or from the standard input (asked without echo on a terminal). Never an
argument and never in a log. A script (the join command, `curl ... | sh`) always hands it in the environment: without it
a piped standard input is read, and there that is the script itself (one of its lines would be eaten as the code).
Without <inst>, the instance's name comes from the package.

In order (export_move.py has the format shared with the origin):
  1. checks gpg, libsodium and Planou's address (https, or http on this computer) before the code is spent;
  2. makes an ephemeral X25519 pair and keeps it in ~/.cache/agent-move/<move> (folder 0700, files 0600) BEFORE the
     claim: a claim whose answer got lost already bound the code to that key, and only the same key and host go on;
  3. shows the 3 words of the public key and this computer's host (the page shows the same ones), and claims the move
     with the code (POST /v1/move/claim); the claim's words must be these 3, otherwise it stops;
  4. follows the move (GET /v1/move/<id>) until the person confirms on the page and the origin uploads the package;
  5. downloads it with Range into the move's folder (a download cut in the middle goes on from where it stopped, in
     this run and in the next one), checks the size and the SHA-256 of the whole file before opening anything;
  6. opens K (crypto_box_seal_open of the sealed_key) and runs the restore of `--restore` (export_restore.py) with the
     passphrase of K handed to gpg through a pipe: K is never on disk nor in an argument. The "planou" block of the
     config stays (the employee is the same one on Planou); data/restored.json gets the move id. Before it, Planou is
     turned on in the watch-core config of this computer when missing ("planou.enabled" and "planou.base_url" with the
     address of this move, which replaces another one written there, watch_core/planou_on.py, PLN1417): an "enabled"
     written false is kept, and said. The runner reads Planou's address from "planou.base_url" of this computer's
     watch-core config, and the package brings the origin's, which may be a loopback one: the restore writes the
     address this command talked to there instead, when it is missing or another one, and says what it was (PLN1416,
     export_vault.base_url; after the step above it finds the same address and says nothing);
  7. tells Planou each step (POST /v1/move/<id>/step: downloaded, restored, logins) and deletes the private key and the
     package as soon as the restore is done. Only once Planou took the step restored does it say how to turn the runner
     on (data/restored.json gets move_told);
  8. asks for the personal logins one by one (Claude Code, az, VPN... from the package's list), on the terminal; one
     skipped stays on the employee's page as "falta login de X" with its command. Without a terminal all of them are
     listed as missing;
  9. deletes the credential and the move's folder. With --aguardar-runner the credential (0600) stays alone, so that
     `--receive --runner-ligado`, once the runner is up, tells Planou (step runner) and then deletes it; without it,
     Planou closes the move by itself when the credential's time ends.

The same command again goes on from where it stopped: the folder of the move (the key, the credential, the partial
package) and data/restored.json with the move id. Only a refused package (SHA-256 or gpg) or a sealed key that does not
open tells Planou an error (the move fails there and the origin turns its runner back on); a network failure, an
interruption or a local error opening the package (disk full) never does: run the same command again while the code's
move lasts. The key and the credential of a refused package go only once Planou took the error (200) or the move is
proven over; otherwise only the refused package goes and the exit is 3 (the same command again downloads it again and
tells Planou).

A move that ended on the page (cancelled, failed, expired) leaves nothing here: its key, credential and package go as
soon as it is proven over (the move's state, a 404 with move_not_found, the credential's time, or a 401 confirmed by the
claim with the code: Planou answers invalid_code for a move that ended badly; a 401 alone may be another command on this
computer that took a new credential for the same move, and without the code the folder stays until the credential's time
ends). A 404 with the generic not_found is a Planou without the move routes (an older version): never an end, the key
stays (exit 3). An
instance this move restored here and Planou never took (the step restored) is set aside in
~/.config/agent-provisioner/departed/<inst>-<date>-mudanca-encerrada, whole (secrets and data kept, as any departed/
copy: an answer lost on the way may hide a move that did end here) and with runner.stopped: the origin turns its runner
back on, and two runners of the same employee must never be. When the move's folder is gone (its credential's time over
by this computer's clock) the claim with the code decides: invalid_code sets the copy aside, code_used (the move still
alive on Planou) keeps it where it is, runner never started. What the restore put outside the instance's folder
(workspace, repositories, memory, the computer's credentials) stays where it is.

A move that ended well (done) answers the claim with 409 move_done (Planou v0.221.0, PLN1385): the restore was taken.
Every claim of this command tells it: the first one (a resume whose GET /v1/move/<id> got a 401: Planou revokes the
credential of an ended move), the one after a 401 in the middle of the run (refused) and the throwaway one when the
move's folder is gone (over_by_claim). With the copy restored here (data/restored.json with the move id or the code's
digest, or the instance the move's folder names) it is this computer's: move_told is set, the key and the credential go,
exit 0, never set aside, and "Para ligar" only when its runner is not up. Without a copy here the move was done on
another computer: exit 14, and only the pair this run made goes.

Exit: 0 ok; 2 usage; 3 Planou unreachable or the download cut (run again); 4 no code or the code is invalid or expired;
5 gpg or libsodium missing; 6 code already used by another computer; 7 the move ended on the page (cancelled, failed,
expired; a restored copy goes aside) or its credential stopped working; 8 the words of Planou differ from this computer's; 9 the wait ran out;
10 package refused (SHA-256, gpg, sealed key) and Planou took the error; 11 runner of an existing instance alive; 12
package of another instance or format; 13 restore stopped halfway or a local error opening the package, such as a full
disk (the key, the credential and the package stay: run again); 14 the move was already done on another computer (the
claim's move_done without a copy restored here).
"""
import getpass, hashlib, http.client, json, os, platform, re, shutil, socket, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

import paths
import export_move as mv
import export_restore
from export_pack import Fail
from watch_core import planou_on, vault
from watch_core.planou import user_agent

PUBLIC_BASE = 'https://app.planou.com'
LOOPBACK = {'127.0.0.1', 'localhost', '::1'}
POLL_S = float(os.environ.get('AGENT_MOVE_POLL_S') or 3)
RETRIES = int(os.environ.get('AGENT_MOVE_RETRIES') or 4)          # download attempts in one run
RETRY_S = float(os.environ.get('AGENT_MOVE_RETRY_S') or 5)
HTTP_TIMEOUT = float(os.environ.get('AGENT_MOVE_HTTP_TIMEOUT_S') or 60)
STALE_H = 48                         # the longest a move credential may last (Planou clamps it to 1..48 h)
CHUNK = 1 << 20
DETAIL_MAX = 300
ENDED = ('cancelled', 'failed', 'expired')
CODE_ENV = ('PLANOU_MOVE_CODE', 'PLANOU_JOIN_CODE')
UUID_RE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
ASIDE = 'mudanca-encerrada'


class Net(Exception):
    """Planou did not answer (network, 5xx, 429): run again."""


class Ended(Fail):
    """The move is over on Planou, proven (its state, a 404, the credential's time, the claim's invalid_code): the
    move's folder is already gone here."""


class Done(Ended):
    """The claim answered 409 move_done: the move ended well, the restore was taken. Not an end to clean up as the other
    Ended (never set aside): finished() decides by the copy restored here. st is the move's folder the claim used."""
    def __init__(self, msg, st=None):
        super().__init__(14, msg)
        self.st = st


class Renewed(Exception):
    """The credential is good again (renewed by the claim, or by another command of this move): the same request once
    more."""


def say(msg=''):
    print(msg, flush=True)


# ---------------------------------------------------------------- local state (~/.cache/agent-move/<move>)

def move_base():
    return os.path.join(os.path.expanduser(os.environ.get('XDG_CACHE_HOME') or '~/.cache'), 'agent-move')


def write_private(path, data):
    """0600 from the start (never a window with wider modes), replaced atomically."""
    tmp = f'{path}.tmp-{os.getpid()}'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode())
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def read_bytes(path):
    try:
        with open(path, 'rb') as f: return f.read()
    except OSError: return None


def parse_time(text):
    """Planou's DateTimeOffset (up to 7 fraction digits, Z or an offset) as an aware datetime; None when unreadable."""
    m = re.fullmatch(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})?', str(text or '').strip())
    if not m: return None
    frac, tz = (m.group(2) or '')[:6], m.group(3) or 'Z'
    try: return datetime.fromisoformat(m.group(1) + (f'.{frac.ljust(6, "0")}' if frac else '') + ('+00:00' if tz == 'Z' else tz))
    except ValueError: return None


class State:
    """The move's folder: secret.key and credential (0600), move.json (ids, host, public key, code digest: no secret),
    package.part / package (the encrypted package) and, after the restore, the instance's name. The logins to redo
    and the code's digest go in the instance's data/restored.json, with the move id."""
    def __init__(self, folder):
        self.dir = folder
        self.info = {}
        try:
            with open(os.path.join(folder, 'move.json'), encoding='utf-8') as f: self.info = json.load(f) or {}
        except (OSError, ValueError): self.info = {}

    def path(self, name): return os.path.join(self.dir, name)

    @property
    def move_id(self): return self.info.get('move_id')

    def keys(self):
        sk = read_bytes(self.path('secret.key'))
        pk = vault.unb64(self.info.get('public_key'), 32) if self.info.get('public_key') else None
        return pk, sk

    def credential(self):
        c = read_bytes(self.path('credential'))
        return c.decode().strip() if c else None

    def save(self, **kw):
        self.info.update(kw)
        write_private(self.path('move.json'), json.dumps(self.info, indent=1))

    def drop(self, *names):
        for n in names:
            try: os.remove(self.path(n))
            except OSError: pass

    def remove(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def new_state(base, host, digest):
    """A pair made and kept before the claim, in pending-<digest of the code>."""
    folder = os.path.join(base, f'pending-{digest}')
    os.makedirs(folder, mode=0o700, exist_ok=True); os.chmod(folder, 0o700)
    pk, sk = mv.new_pair()
    write_private(os.path.join(folder, 'secret.key'), sk)
    st = State(folder)
    st.save(public_key=vault.b64(pk), host=host, code_digest=digest, created=datetime.now(timezone.utc).isoformat())
    return st


def states(base):
    out = []
    try: names = os.listdir(base)
    except OSError: return out
    for n in names:
        d = os.path.join(base, n)
        if os.path.isdir(d) and not os.path.islink(d) and os.path.isfile(os.path.join(d, 'move.json')):
            out.append(State(d))
    return out


def purge_stale(base):
    """Moves older than any credential may last, and those whose credential's time is over (Planou ended them: a move's
    credential never lasts past its first expiry, the claim again keeps it): their keys and packages go."""
    limit, now = time.time() - STALE_H * 3600, datetime.now(timezone.utc)
    for st in states(base):
        try:
            t = parse_time(st.info.get('credential_expires_at'))
            if os.stat(st.path('move.json')).st_mtime < limit or (t and t <= now): st.remove()
        except OSError: pass


def find_state(base, base_url, digest):
    """The folder of this move: by the code's digest when there is a code; without one, the most recent move of this
    Planou whose credential still lasts."""
    now = datetime.now(timezone.utc)
    mine = [s for s in states(base) if s.info.get('base_url', base_url) == base_url]
    if digest:
        for s in mine:
            if s.info.get('code_digest') == digest: return s
        return None
    live = [s for s in mine if s.credential() and (parse_time(s.info.get('credential_expires_at')) or now) > now]
    live.sort(key=lambda s: os.stat(s.path('move.json')).st_mtime, reverse=True)
    return live[0] if live else None


# ---------------------------------------------------------------- Planou

def normalize_base(url):
    url = url.strip().rstrip('/')
    return url if url.endswith('/v1') else url + '/v1'


def base_problem(url):
    u = urllib.parse.urlparse(url)
    if u.scheme == 'https' and u.hostname: return None
    if u.scheme == 'http' and u.hostname in LOOPBACK: return None
    return ('precisa ser https (ex.: https://app.planou.com) ou http na própria máquina (127.0.0.1, localhost ou ::1): '
            'o pacote e a credencial nunca passam sem criptografia pela rede')


class Api:
    def __init__(self, base, host):
        self.base, self.host, self.credential = base, host, None
        self.code = self.computer = self.move_id = self.digest = None    # the code only in memory, for the whole run
        self.reclaimed = False
        self.made = False                     # the move's folder was made by this run (a pair before the claim)

    def request(self, method, path, body=None, auth=True, headers=None):
        h = {'User-Agent': user_agent('agent'), 'Accept': 'application/json', **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode(); h['Content-Type'] = 'application/json'
        if auth:
            h['Authorization'] = f'Bearer {self.credential}'; h['X-Move-Host'] = self.host
        return urllib.request.Request(self.base + path, data=data, method=method, headers=h)

    def call(self, method, path, body=None, auth=True):
        """(status, json). 5xx, 429 and the network are Net; any other status comes back with its body."""
        try:
            with urllib.request.urlopen(self.request(method, path, body, auth), timeout=HTTP_TIMEOUT) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            try: raw = e.read()
            except OSError: raw = b''
            if e.code >= 500 or e.code == 429: raise Net(f'o Planou respondeu {e.code}') from None
            try: return e.code, json.loads(raw) if raw else None
            except ValueError: return e.code, None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
            raise Net(e.__class__.__name__) from None

    def step(self, move_id, step, state, detail=None):
        return self.call('POST', f'/move/{move_id}/step', step_body(step, state, detail))


def step_body(step, state, detail=None):
    body = {'step': step, 'state': state}
    if detail: body['detail'] = clip(detail)
    return body


def clip(text, n=DETAIL_MAX):
    t = ' '.join(str(text).split())
    return t if len(t) <= n else t[:n - 3] + '...'


def error_of(body):
    e = (body or {}).get('error') if isinstance(body, dict) else None
    return (e.get('code'), e.get('message')) if isinstance(e, dict) else (None, None)


def move_gone(status, body):
    """A 404 with error.code move_not_found: Planou has the move routes and the move is not there (deleted), proof that
    it is over (Planou v0.221.0). For its own move Planou answers 401 once it ends; this is the rare deleted one."""
    return status == 404 and error_of(body)[0] == 'move_not_found'


def no_route(status, body):
    """A 404 with the generic error.code not_found: a /v1 route this Planou does not know (UseStatusCodePages in
    Program.cs), as an older version without the hosted move. Never an end: the key stays. A 404 without Planou's JSON
    (a proxy, a page of the tunnel) is never one either."""
    return status == 404 and error_of(body)[0] == 'not_found'


NO_ROUTE = ('o Planou respondeu 404 not_found na rota da mudança (uma versão sem a mudança hospedada?): nada foi apagado; '
            'confira a versão do Planou e rode o mesmo comando de novo')


# ---------------------------------------------------------------- the code

def code_from_env():
    code = None
    for k in CODE_ENV:
        v = os.environ.pop(k, None)               # nothing started from here inherits it
        if v and not code: code = v.strip()
    return code


def code_from_stdin():
    try:
        if sys.stdin and sys.stdin.isatty():
            return getpass.getpass('código da mudança (PLN-XXXX-XXXX, da página do funcionário): ').strip()
        line = sys.stdin.readline() if sys.stdin else ''
        return line.strip()
    except (EOFError, OSError, ValueError):
        return ''


# ---------------------------------------------------------------- download

def download(api, st, size, sha):
    """The package into st/package, with Range from what is already in package.part. Checks size and SHA-256 of the
    whole file. A cut connection goes on from where it stopped (RETRIES attempts here; then the same command again)."""
    final, part = st.path('package'), st.path('package.part')
    if os.path.isfile(final) and os.path.getsize(final) == size and file_sha(final) == sha: return final
    st.drop('package')
    fresh_tries = 1                                   # a mismatch after a resumed download: once more from zero
    attempt = 0
    while True:
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        if have > size:
            st.drop('package.part'); have = 0
        resumed = have > 0
        if have < size:
            try:
                fetch(api, st, part, have, size)
            except Renewed:
                continue
            except Net as e:
                attempt += 1
                got = os.path.getsize(part) if os.path.isfile(part) else 0
                if attempt >= RETRIES:
                    raise Fail(3, f'download interrompido em {mb(got)} de {mb(size)} ({e}): rode o mesmo comando de novo, '
                                  'ele continua de onde parou')
                say(f'  download parou em {mb(got)} de {mb(size)} ({e}); continuando em {RETRY_S:.0f} s')
                time.sleep(RETRY_S)
                continue
        got_sha = file_sha(part)
        if os.path.getsize(part) == size and got_sha == sha:
            os.replace(part, final)
            return final
        st.drop('package.part')
        if resumed and fresh_tries:
            fresh_tries -= 1
            say('  o pacote retomado não confere; baixando de novo do começo')
            continue
        return None


def fetch(api, st, part, have, size):
    headers = {'Accept': 'application/octet-stream'}
    if have: headers['Range'] = f'bytes={have}-'
    req = api.request('GET', f'/move/{st.move_id}/package', headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=HTTP_TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code == 416:                             # asked past the end: start again
            try: os.remove(part)
            except OSError: pass
            raise Net('416') from None
        if e.code >= 500 or e.code == 429: raise Net(f'o Planou respondeu {e.code}') from None
        try: body = json.loads(e.read() or b'null')
        except (ValueError, OSError): body = None
        code, msg = error_of(body)
        if e.code == 401: refused(api, st)            # Renewed (the same request again), Ended or Fail
        s = status_of(api, st)                         # 409 not_ready, 404: over (Ended), or not downloadable any more
        if e.code == 404 and code != 'move_not_found':   # not Planou's (a proxy) or no route, the move alive: try again
            raise Net('o Planou respondeu 404 sem ser ele (proxy ou túnel)') from None
        raise Fail(7, f'o pacote não está mais disponível no Planou ({code or e.code}, mudança em {s.get("state")}): '
                      f'{msg or "confira a página do funcionário"}') from None
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        raise Net(e.__class__.__name__) from None
    with r:
        if r.status == 206:
            m = re.match(r'bytes (\d+)-', r.headers.get('Content-Range') or '')
            if not m or int(m.group(1)) != have: raise Net('Content-Range inesperado')
            mode = 'ab'
        else:                                          # 200: the whole file (Range ignored)
            mode = 'wb'
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == 'ab' else os.O_TRUNC), 0o600)
        with os.fdopen(fd, mode) as f:
            try:
                while True:
                    b = r.read(CHUNK)
                    if not b: break
                    f.write(b)
                    if f.tell() > size: break
            except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException) as e:
                f.flush(); os.fsync(f.fileno())
                raise Net(e.__class__.__name__) from None
            f.flush(); os.fsync(f.fileno())
    if os.path.getsize(part) < size: raise Net('conexão fechada antes do fim')


def file_sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(CHUNK), b''): h.update(b)
    return h.hexdigest()


def mb(n):
    return f'{n / (1024 * 1024):.1f} MB' if n >= 1024 * 1024 else f'{max(1, round(n / 1024))} KB' if n else '0 KB'


# ---------------------------------------------------------------- logins

def tty():
    """Where to ask the logins: AGENT_RECEIVE_TTY (a file of answers, for the tests) or the terminal; None without one."""
    p = os.environ.get('AGENT_RECEIVE_TTY')
    try:
        if p: return open(p, 'r', encoding='utf-8'), sys.stdout
        t = open('/dev/tty', 'r+', encoding='utf-8')
        return t, t
    except OSError:
        return None, None


def ask_logins(api, st, logins):
    """One by one: the person does each login in another terminal and presses Enter, or p to skip. (done, missing)."""
    n = len(logins)
    if not n:
        return [], []
    inp, out = tty()
    done, missing = [], []
    say(f'-- logins pessoais deste computador ({n}): cada um num outro terminal ou janela; Enter quando terminar, '
        'p para pular')
    try:
        for i, e in enumerate(logins, 1):
            what, how = str(e.get('what') or '?'), str(e.get('how') or '')
            if inp is None:
                missing.append(e); continue
            out.write(f'  [{i}/{n}] {what}: {how}\n  Enter quando terminar, p para pular: '); out.flush()
            ans = inp.readline()
            if inp is not out: out.write('\n')
            if not ans or ans.strip().lower() in ('p', 'pular'):
                missing.append(e)
            else:
                done.append(e)
            post_quiet(api, st, 'logins', 'running', f'{len(done)} de {n}')
    finally:
        if inp is not None and inp is not sys.stdin: inp.close()
        if out is not None and out is not sys.stdout:
            try: out.close()
            except OSError: pass
    if inp is None:
        say('  sem terminal para perguntar: todos ficam como falta de login')
    for e in missing: say(f'  falta login de {e.get("what")}: {e.get("how")}')
    return done, missing


def logins_detail(done, missing):
    n = len(done) + len(missing)
    if not n: return 'nenhum login pessoal'
    text = f'{len(done)} de {n}'
    if missing:
        text += '; falta login de ' + '; '.join(f'{e.get("what")} ({e.get("how")})' for e in missing)
    return clip(text)


# ---------------------------------------------------------------- the steps

CRED_GONE = ('a credencial da mudança parou de valer, e sem o código não dá para saber se a mudança terminou (concluída, '
             'ou cancelada, falhou ou venceu na página) ou se outro comando neste computador pegou uma credencial nova. Rode o mesmo '
             'comando com o código no ambiente (PLANOU_JOIN_CODE=<código>): se a mudança terminou, a chave e o pacote '
             'daqui são apagados; sem isso, eles saem sozinhos quando o prazo da credencial acabar')


def ended(st, why, code=7):
    """The move is over on Planou: its private key, credential and package open nothing any more and go now."""
    st.remove()
    return Ended(code, why)


def ended_text(state=None, detail=None):
    what = {'cancelled': 'foi cancelada', 'failed': 'falhou', 'expired': 'venceu'}.get(state, 'terminou (cancelada, falhou ou venceu)')
    return f'a mudança {what} na página' + (f' ({clip(detail, 160)})' if detail else '')


def refused(api, st):
    """A 401 on the move's credential: Planou ended the move (it revokes the credential of an ended move), or another
    command on this computer took a new credential for the same move (the claim with the same key). Raises Renewed
    when the credential is good again, Ended when the claim (invalid_code, code_used) or the credential's time proves
    the move over, Done when the claim answers move_done (ended well: finished() decides by the copy here), Fail 7 when
    nothing proves it (no code here: the folder stays until the credential's time ends)."""
    disk = st.credential()
    if disk and disk != api.credential:               # another command of this move wrote a new one: use it
        api.credential = disk
        raise Renewed()
    if api.code and not api.reclaimed:
        api.reclaimed = True                           # once per run: two commands never take turns renewing
        try:
            resp = claim(api, st, api.code, api.computer)
        except Fail as e:
            if e.code in (4, 6): raise ended(st, ended_text()) from None
            raise
        if resp.get('move_id') != st.move_id:
            raise Fail(7, 'o Planou devolveu outra mudança para este código: peça um novo comando na página do funcionário')
        write_private(st.path('credential'), resp['credential'])
        st.save(credential_expires_at=resp.get('credential_expires_at') or st.info.get('credential_expires_at'))
        api.credential = resp['credential']
        raise Renewed()
    t = parse_time(st.info.get('credential_expires_at'))
    if t and t <= datetime.now(timezone.utc):
        raise ended(st, 'o prazo da credencial da mudança acabou; ' + ended_text('expired'))
    raise Fail(7, CRED_GONE)


def authed(api, st, method, path, body=None):
    """api.call with the move's credential; a 401 goes through refused() (bounded: one renewal by the claim)."""
    for _ in range(3):
        code, resp = api.call(method, path, body)
        if code != 401: return code, resp
        try: refused(api, st)
        except Renewed: continue
    raise Fail(7, CRED_GONE)


def status_of(api, st):
    """The move as Planou sees it now; Ended when it is over."""
    try:
        code, s = authed(api, st, 'GET', f'/move/{st.move_id}')
    except Net as e:
        raise Fail(3, f'o Planou não respondeu ({e}): rode o mesmo comando de novo') from None
    if move_gone(code, s): raise ended(st, 'a mudança não existe mais no Planou')
    if no_route(code, s): raise Fail(3, NO_ROUTE)
    if code != 200 or not isinstance(s, dict):
        raise Fail(3, f'resposta inesperada do Planou ({code}): rode o mesmo comando de novo')
    if s.get('state') in ENDED: raise ended(st, ended_text(s.get('state'), s.get('detail')))
    return s


def post(api, st, step, state, detail=None):
    """A step Planou must know; a failure here stops (the same command again tells it). A refusal (409 not_ready,
    move_changed) asks the move's state: over (Ended), or this move's step restored already taken (by another command
    of this move: goes on)."""
    try:
        code, body = authed(api, st, 'POST', f'/move/{st.move_id}/step', step_body(step, state, detail))
    except Net as e:
        raise Fail(3, f'não consegui avisar o Planou do passo {step} ({e}): rode o mesmo comando de novo') from None
    if code == 200: return body
    c, msg = error_of(body)
    s = status_of(api, st)
    if step == 'restored' and state == 'done' and s.get('state') in ('restored', 'done'): return s
    raise Fail(7, f'o Planou recusou o passo {step} ({c or code}): {msg or ""}'.rstrip(': '))


def post_quiet(api, st, step, state, detail=None):
    try: api.step(st.move_id, step, state, detail)
    except Net: pass


def refuse(api, st, step, detail, why):
    """A refused package (SHA-256, sealed key, gpg). Planou must take the error (the move fails there and the origin
    turns its runner back on) before this computer forgets the move: the key and the credential go only after a 200 on
    the error step or a proven end (Ended); otherwise only the refused package goes and the same command again
    downloads it again and tells Planou (Fail 3)."""
    st.drop('package', 'package.part')

    def keep(reason):
        return Fail(3, f'{why}. O Planou ainda não soube do erro ({reason}). A chave e a credencial desta mudança ficam '
                       'neste computador (o pacote recusado foi apagado): rode o mesmo comando de novo, que baixa o pacote '
                       'outra vez e avisa o Planou')
    try:
        code, body = authed(api, st, 'POST', f'/move/{st.move_id}/step', step_body(step, 'error', detail))
    except Net as e:
        raise keep(f'o Planou não respondeu: {e}') from None
    except Ended:
        raise
    except Fail as e:                                  # a 401 nothing proves over (CRED_GONE)
        raise keep(str(e)) from None
    if code == 200 and isinstance(body, dict) and body.get('state') in ENDED:
        st.remove()
        raise Fail(10, f'{why}. Recusado, nada foi restaurado. A mudança falhou e o funcionário segue no computador de '
                       'origem; peça um novo comando')
    s = status_of(api, st)                             # Ended when over (the folder goes); alive: keep
    raise keep(f'o Planou respondeu {error_of(body)[0] or code}, mudança em {s.get("state")}')


def restored_marks():
    """{instance: data/restored.json} of the instances restored by --receive (they carry a move_id)."""
    base, out = paths.wc.agent_base(), {}
    try: names = os.listdir(base)
    except OSError: return out
    for n in names:
        p = os.path.join(base, n, 'data', 'restored.json')
        try:
            with open(p, encoding='utf-8') as f: d = json.load(f)
        except (OSError, ValueError): continue
        if isinstance(d, dict) and d.get('move_id'): out[n] = d
    return out


def restored_here(move_id=None, digest=None):
    """(instance, its restored.json) restored from this move (by id, or by the code's digest); (None, None)."""
    for n, d in restored_marks().items():
        if (move_id and d.get('move_id') == move_id) or (digest and d.get('move_code') == digest): return n, d
    return None, None


def mark_told(name):
    """Planou took the step restored: from now on the instance is this computer's (data/restored.json move_told)."""
    p = os.path.join(paths.wc.agent_base(), name, 'data', 'restored.json')
    try:
        with open(p, encoding='utf-8') as f: d = json.load(f)
    except (OSError, ValueError): return
    if not isinstance(d, dict) or d.get('move_told'): return
    d['move_told'] = True
    tmp = f'{p}.tmp-{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def aside(name, why):
    """The move ended before Planou took the restore: the origin turns its runner back on, so the copy restored here
    must never be turned on (two runners of the same employee). runner.stopped holds any relaunch and the whole
    folder (with its team .session) goes to departed/<inst>-<date>-mudanca-encerrada; nothing is deleted (a lost answer
    of the step restored looks the same as a cancel here). Returns the Fail to raise."""
    root = os.path.join(paths.wc.agent_base(), name)
    pid = export_restore.runner_alive(root)
    if pid:
        return Fail(11, f'{why}, e o runner de {name} está ligado aqui (pid {pid}): o funcionário segue no computador de '
                        f'origem, então pare já este (bash {os.path.join(paths.SCRIPTS, "runner.sh")} {name} stop) e rode '
                        'o mesmo comando de novo, que põe a cópia de lado')
    runner = os.path.join(root, 'cache', 'runner')
    os.makedirs(runner, exist_ok=True)
    with open(os.path.join(runner, 'runner.stopped'), 'w') as f: f.write(time.strftime('%Y-%m-%dT%H:%M:%S') + '\n')
    p = os.path.join(root, 'data', 'restored.json')
    try:
        with open(p, encoding='utf-8') as f: d = json.load(f)
        if isinstance(d, dict):
            d.update(move_ended=clip(why), set_aside=datetime.now().isoformat(timespec='seconds'))
            with open(p, 'w', encoding='utf-8') as f: json.dump(d, f, ensure_ascii=False, indent=1)
    except (OSError, ValueError): pass
    base = os.path.join(os.path.expanduser('~/.config/agent-provisioner/departed'),
                        f'{name}-{datetime.now().strftime("%Y%m%d%H%M%S")}-{ASIDE}')
    dest, n = base, 1
    while os.path.lexists(dest): dest, n = f'{base}~{n}', n + 1
    os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
    shutil.move(root, dest)
    sess = os.path.join(os.path.expanduser('~/.config/team'), name + '.session')
    if os.path.isfile(sess): shutil.move(sess, os.path.join(dest, name + '.session'))
    return Fail(7, f'{why}, antes de o Planou aceitar o restore. A cópia restaurada aqui NÃO deve ser ligada: quando a '
                   'mudança não termina aqui a origem religa o runner, e seriam dois runners do mesmo funcionário. Ela '
                   f'foi posta de lado em {dest}, com o runner travado (runner.stopped); o workspace, os repositórios e as '
                   'credenciais do computador ficam onde o restore pôs. Chave privada, credencial e pacote da mudança '
                   'apagados deste computador. Confira na página do funcionário onde ele está; para trazê-lo, peça um '
                   'novo comando lá')


def over_here(e, api):
    """An Ended move. The instance it restored here stays when Planou had taken the restore (the move just reached
    its end there: done); otherwise it is set aside."""
    here, mark = restored_here(api.move_id, api.digest)
    if here and (mark or {}).get('move_told'):
        say(f'== {here} já foi recebido desta mudança neste computador; a mudança terminou no Planou ({e}); chave, '
            'credencial e pacote apagados daqui')
        start_hint(here)
        return 0
    if here: raise aside(here, str(e))
    raise Fail(e.code, f'{e}. Nada foi ligado aqui; chave privada, credencial e pacote desta mudança apagados deste '
                       'computador. Para trazer o funcionário, peça um novo comando na página')


def finished(e, api):
    """The claim's move_done: the move ended well on Planou. The copy restored here (by the move id, the code's digest
    or the instance the move's folder names) is this computer's for good: move_told, the key and the credential go,
    exit 0 (never set aside: the origin does not turn its runner back on). Without one, the move was done on another
    computer: Fail 14, and only the folder this run made goes."""
    st = e.st
    move_id = (st.move_id if st else None) or api.move_id
    here, _ = restored_here(move_id, api.digest)
    named = st.info.get('instance') if st else None
    if not here and named and os.path.isdir(os.path.join(paths.wc.agent_base(), named)) \
            and (restored_marks().get(named) or {}).get('move_id') in (None, move_id):    # never another move's copy
        here = named
    if not here:
        if st and api.made: st.remove()
        raise Fail(14, 'esta mudança já foi concluída em outro computador: o funcionário já está lá, e nenhuma cópia dele '
                       'desta mudança foi restaurada neste. Nada foi restaurado nem apagado aqui. Para trazê-lo para cá, '
                       'peça um novo comando na página do funcionário')
    mark_told(here)
    if st: st.remove()
    say(f'== a mudança já terminou: {here} já foi recebido neste computador e o Planou aceitou o restore; chave privada '
        'e credencial da mudança apagadas daqui')
    pid = export_restore.runner_alive(os.path.join(paths.wc.agent_base(), here))
    if pid: say(f'o runner de {here} já está ligado (pid {pid})')
    else: start_hint(here)
    return 0


def start_hint(name):
    for line in [''] + export_restore.start_lines(name): say(line)


def claim(api, st, code, computer):
    pk, _ = st.keys()
    body = {'code': code, 'public_key': vault.b64(pk), 'host': api.host, 'os': platform.system().lower()[:40] or None}
    if computer: body['computer'] = computer
    try:
        status, resp = api.call('POST', '/move/claim', body, auth=False)
    except Net as e:
        raise Fail(3, f'o Planou não respondeu ao pedido da mudança ({e}): rode o mesmo comando de novo') from None
    if status == 200 and isinstance(resp, dict) and resp.get('move_id') and resp.get('credential'):
        return resp
    c, msg = error_of(resp)
    if c == 'move_done':
        raise Done(msg or 'Esta mudança já foi concluída: o funcionário já está no computador novo.', st)
    if c == 'code_used':
        raise Fail(6, msg or 'Este código já foi usado por outro computador. Peça um novo comando na página do funcionário.')
    if c == 'invalid_code':
        raise Fail(4, msg or 'Código inválido, expirado ou já usado. Peça um novo comando na página do funcionário.')
    raise Fail(2 if status in (400, 422) else 3, f'o Planou recusou o pedido da mudança ({c or status}): {msg or ""}'.rstrip(': '))


def wait_uploaded(api, st, deadline):
    """Follows the move until the package is in Planou. Returns the status."""
    told = None
    while True:
        try:
            code, s = authed(api, st, 'GET', f'/move/{st.move_id}')
        except Net as e:
            s, code = None, None
            if told != 'net': say(f'  o Planou não respondeu ({e}); tentando de novo'); told = 'net'
        if move_gone(code, s): raise ended(st, 'a mudança não existe mais no Planou')
        if no_route(code, s): raise Fail(3, NO_ROUTE)
        if code == 404 and told != 'net':              # not Planou's JSON (a proxy): never an end, ask again
            say('  o Planou respondeu 404 sem dizer que a mudança acabou; tentando de novo'); told = 'net'
        if code == 200 and isinstance(s, dict):
            state = s.get('state')
            if state in ('uploaded', 'restored', 'done'): return s
            if state in ENDED: raise ended(st, ended_text(state, s.get('detail')))
            if state != told:
                told = state
                if state == 'claimed':
                    say('  esperando a confirmação: na página do funcionário, confira o computador e as 3 palavras e toque em '
                        '"É este computador"')
                elif state in ('confirmed', 'uploading'):
                    say('  confirmado: o computador de origem está empacotando e enviando o funcionário'
                        + (f' ({state})' if state == 'uploading' else ''))
        if time.time() > deadline:
            raise ended(st, 'o tempo da mudança acabou antes de o pacote chegar', 9)
        time.sleep(POLL_S)


def over_by_claim(api, base, host, digest):
    """Without the move's folder, the claim with the code and a throwaway pair: invalid_code proves the move over
    (True); code_used is a move still alive on the key that went (False); move_done raises Done (ended well: the copy
    here stays). The pair goes right after; the network is Fail 3 (nothing set aside)."""
    probe = new_state(base, host, digest)
    try:
        claim(api, probe, api.code, api.computer)
    except Fail as e:
        if e.code == 4: return True
        if e.code == 6: return False
        raise
    finally:
        probe.remove()
    return False                     # taken by the throwaway pair: never for a move restored here (never waiting again)


def deadline_of(st):
    t = parse_time(st.info.get('credential_expires_at'))
    return t.timestamp() if t else time.time() + 2 * 3600


# ---------------------------------------------------------------- the command

def parse(rest):
    opts = {'base': None, 'computer': None, 'bootstrap': False, 'vault': 'auto', 'keep_credential': False,
            'runner_up': False}
    i, asked = 0, set()
    while i < len(rest):
        a = rest[i]
        if a == '--receive': i += 1; continue
        if a in ('--base-url', '--name') and i + 1 < len(rest):
            opts['base' if a == '--base-url' else 'computer'] = rest[i + 1]; i += 2; continue
        if a == '--bootstrap': opts['bootstrap'] = True; i += 1; continue
        if a in ('--cofre-chave-nova', '--sem-cofre'):
            opts['vault'] = 'new' if a == '--cofre-chave-nova' else 'off'; asked.add(a); i += 1; continue
        if a == '--aguardar-runner': opts['keep_credential'] = True; i += 1; continue
        if a == '--runner-ligado': opts['runner_up'] = True; i += 1; continue
        if mv.normalize_code(a) and re.fullmatch(r'PLN[A-Z0-9]{8}', mv.normalize_code(a)):
            raise Fail(2, 'o código nunca vai em argumento (ficaria no histórico e na lista de processos): use '
                          'PLANOU_JOIN_CODE=<código> no ambiente ou a entrada padrão')
        raise Fail(2, 'uso: agent.py [<instância>] --receive [--base-url URL] [--name NOME] [--bootstrap] '
                      '[--cofre-chave-nova | --sem-cofre] [--aguardar-runner]; argumento desconhecido na posição '
                      f'{i + 1} (não repetido aqui: pode ser o código)')
    if len(asked) > 1:
        raise Fail(2, '--cofre-chave-nova e --sem-cofre não andam juntas')
    if opts['computer'] is not None and (len(opts['computer']) > 80 or any(ord(c) < 32 for c in opts['computer'])):
        raise Fail(2, '--name: até 80 caracteres, sem caracteres de controle')
    return opts


def preflight():
    if not shutil.which('gpg'): raise Fail(5, 'gpg não instalado (sudo apt install gnupg)')
    try:
        vault.sodium()
    except vault.SodiumMissing:
        st, why = vault.ensure_pynacl()
        if st not in ('ok', 'installed'): raise Fail(5, f'sem libsodium neste computador ({why})')


def receive(name, opts):
    base_url = normalize_base(opts['base'] or os.environ.get('PLANOU_BASE_URL') or PUBLIC_BASE)
    problem = base_problem(base_url)
    if problem: raise Fail(2, f'endereço do Planou: {problem}')
    code = code_from_env()
    host = socket.gethostname()
    os.umask(0o077)
    base = move_base()
    os.makedirs(base, mode=0o700, exist_ok=True); os.chmod(base, 0o700)
    purge_stale(base)
    api = Api(base_url, host)

    if opts['runner_up']:
        return runner_up(api, base, base_url, name)

    preflight()
    api.computer = opts['computer']
    if not code and not (sys.stdin and sys.stdin.isatty()):
        code = code_from_stdin() or None           # a piped code wins over the resume without code
    try:
        return take(api, base, base_url, host, name, opts, code)
    except Done as e:
        return finished(e, api)
    except Ended as e:
        return over_here(e, api)


def take(api, base, base_url, host, name, opts, code):
    api.code = code
    digest = api.digest = mv.code_digest(base_url, code) if code else None
    if digest:
        done_here, mark = restored_here(digest=digest)
        st = find_state(base, base_url, digest)
        if done_here and not st:
            if (mark or {}).get('move_told'):
                say(f'== {done_here} já foi recebido desta mudança neste computador; nada a fazer')
                start_hint(done_here)
                return 0
            # restored here, never taken by Planou, and the move's folder gone (its credential's time over by this
            # computer's clock): only the claim with the code proves the end
            if over_by_claim(api, base, host, digest): raise aside(done_here, 'a mudança terminou')
            raise Fail(7, f'{done_here} foi restaurado desta mudança neste computador, mas o Planou ainda não aceitou o '
                          'restore, e a chave e a credencial da mudança não estão mais aqui (saíram quando o prazo da '
                          'credencial acabou pelo relógio deste computador). Para o Planou a mudança segue: NÃO ligue o '
                          f'runner de {done_here}. Confira a página do funcionário: se ela já mostra o restore neste '
                          'computador, ele é daqui; senão, cancele a mudança lá e rode o mesmo comando de novo, que põe '
                          'a cópia de lado')
    st = find_state(base, base_url, digest)
    status = None
    if st and st.move_id and st.credential():
        api.move_id = st.move_id
        api.credential = st.credential()
        api.host = st.info.get('host') or host
        try:
            c, s = api.call('GET', f'/move/{st.move_id}')
        except Net as e:
            raise Fail(3, f'o Planou não respondeu ({e}): rode o mesmo comando de novo') from None
        if move_gone(c, s): raise ended(st, 'a mudança não existe mais no Planou')
        if no_route(c, s): raise Fail(3, NO_ROUTE)
        if c == 404:
            raise Fail(3, 'o Planou respondeu 404 sem dizer que a mudança acabou (um proxy no caminho?): nada foi apagado; '
                          'rode o mesmo comando de novo')
        if c == 200 and isinstance(s, dict):
            if s.get('state') in ENDED: raise ended(st, ended_text(s.get('state'), s.get('detail')))
            status = s
            say(f'== mudança {st.move_id}: retomando ({s.get("state")})')
    if status is None:
        if not code:
            code = api.code = code_from_stdin()
            if not code:
                if st and st.move_id: raise Fail(7, CRED_GONE)
                raise Fail(4, 'sem o código da mudança: PLANOU_JOIN_CODE=<código> no ambiente ou na entrada padrão')
            digest = api.digest = mv.code_digest(base_url, code)
            st = find_state(base, base_url, digest)
        if not mv.normalize_code(code): raise Fail(4, 'o código não tem a forma PLN-XXXX-XXXX')
        fresh = st is None
        if fresh: st = new_state(base, host, digest); api.made = True
        api.host = st.info.get('host') or host
        pk, _ = st.keys()
        if not pk: raise Fail(7, 'a chave desta mudança já foi apagada aqui: peça um novo comando na página do funcionário')
        local = mv.words(pk)
        say(f'== levar o funcionário para este computador ({api.host})')
        say(f'   as 3 palavras deste computador: {" ".join(local)}')
        say('   a página do funcionário mostra o mesmo computador e as mesmas palavras: só confirme lá se baterem')
        if st.move_id: api.move_id = st.move_id
        try:
            resp = claim(api, st, code, opts['computer'])
        except Fail as e:
            if e.code in (4, 6):
                # the code no longer takes this computer's key: a move already claimed here is over (Planou answers
                # invalid_code for an ended move); a pair made for it has nothing to open
                if st.move_id: raise ended(st, ended_text()) from None
                st.remove()
            raise
        if list(resp.get('words') or []) != local:
            st.remove()
            raise Fail(8, 'as palavras que o Planou devolveu não são as deste computador: não confirme na página e peça um '
                          'novo comando (a chave deste computador foi apagada)')
        if not UUID_RE.fullmatch(str(resp.get('move_id'))) or (st.move_id and resp['move_id'] != st.move_id):
            st.remove()
            raise Fail(7, 'o Planou devolveu um id de mudança fora do formato: nada foi gravado; peça um novo comando na '
                          'página do funcionário')
        write_private(st.path('credential'), resp['credential'])
        st.save(move_id=resp['move_id'], agent_id=resp.get('agent_id'), name=resp.get('name'), base_url=base_url,
                credential_expires_at=resp.get('credential_expires_at'))
        target = os.path.join(base, resp['move_id'])
        if os.path.abspath(st.dir) != os.path.abspath(target):
            if os.path.isdir(target): shutil.rmtree(target, ignore_errors=True)
            os.replace(st.dir, target)
            st = State(target)
        api.credential, api.move_id = st.credential(), st.move_id
        say(f'   mudança {st.move_id} do funcionário {resp.get("name")}; credencial até {resp.get("credential_expires_at")}')

    st.save(last_run=datetime.now(timezone.utc).isoformat())
    if status is None or status.get('state') not in ('uploaded', 'restored', 'done'):
        status = wait_uploaded(api, st, deadline_of(st))
    state = status.get('state')
    here, mark = restored_here(st.move_id)
    if not here and state in ('restored', 'done'):
        st.remove()
        raise Fail(7, 'o Planou diz que o pacote já foi restaurado e não o guarda mais, mas não neste computador: peça um '
                      'novo comando na página do funcionário')
    # this computer took the employee on purpose: Planou on in the watch-core config when missing, with the address of
    # this move, before the restore (whose vault check reads it) and again on a rerun (PLN1417)
    for line in planou_on.ensure(api.base, authoritative=True): say(f'   {line}')
    if not here:
        here = place(api, st, status, name, opts)
        here, mark = restored_here(st.move_id)
    else:
        say(f'== {here} já foi restaurado desta mudança neste computador')
    st.save(instance=here)
    st.drop('secret.key', 'package', 'package.part')           # K's work is over: the key and the package go now
    told = {(x.get('step'), x.get('state')) for x in status.get('steps') or [] if isinstance(x, dict)}
    if state not in ('restored', 'done'):
        try:
            post(api, st, 'restored', 'done', f'instância {here}')
        except Ended:
            raise
        except Fail as e:
            raise Fail(e.code, f'{e}. O Planou ainda não aceitou o restore: NÃO ligue o runner de {here} antes de o mesmo '
                               'comando terminar (se a mudança tiver terminado na página, ele põe a cópia de lado)') from None
    mark_told(here)
    if state != 'done':
        if ('logins', 'done') not in told:
            logins = [e for e in (mark or {}).get('logins') or [] if isinstance(e, dict)]
            done, missing = ask_logins(api, st, logins)
            post(api, st, 'logins', 'done', logins_detail(done, missing))
    if opts['keep_credential'] and state != 'done':
        say(f'credencial da mudança guardada (0600) até o runner subir: depois de ligá-lo, agent.py {here} --receive '
            '--runner-ligado avisa o Planou e a apaga')
    else:
        st.remove()
        say('chave privada, credencial e pacote baixado apagados deste computador')
    say(f'== {here}: mudança recebida neste computador')
    start_hint(here)
    return 0


def place(api, st, status, name, opts):
    """Download, check, open K and restore. Returns the instance's name."""
    size, sha = status.get('size'), status.get('sha256')
    if not isinstance(size, int) or size <= 0 or not re.fullmatch(r'[0-9a-f]{64}', str(sha or '')):
        raise Fail(3, 'o Planou não informou o tamanho e o SHA-256 do pacote: rode o mesmo comando de novo')
    say(f'-- baixando o pacote ({mb(size)})')
    pkg = download(api, st, size, sha)
    if not pkg:
        refuse(api, st, 'downloaded', 'o pacote baixado não confere com o SHA-256 do Planou: recusado',
               'o pacote baixado não confere com o SHA-256 informado')
    post(api, st, 'downloaded', 'done', mb(size))
    say('   pacote baixado e conferido (SHA-256)')
    pk, sk = st.keys()
    try:
        if not sk or not pk: raise mv.SealedKeyError('key')
        key = mv.open_key(status.get('sealed_key'), pk, sk)
    except mv.SealedKeyError:
        refuse(api, st, 'restored', 'a chave do pacote não abre com a chave deste computador',
               'a chave do pacote não abre com a chave deste computador')
    post_quiet(api, st, 'restored', 'running')
    ropts = {'file': pkg, 'passfile': None, 'sem_planou': False, 'vault': opts['vault'], 'bootstrap': opts['bootstrap'],
             'name': name, 'move': {'move_id': st.move_id, 'move_code': st.info.get('code_digest')}, 'logins': False,
             'base_url': api.base}
    try:
        man = export_restore.restore(ropts, password=mv.passphrase(key))
    except Fail as e:
        if e.code == 10:
            refuse(api, st, 'restored', 'o pacote não abriu (gpg): recusado', str(e).rstrip('.'))
        if e.code == 13:                               # local (a full disk, halfway): Planou hears nothing, all stays
            raise Fail(13, f'{e}. A mudança segue: a chave, a credencial e o pacote ficam neste computador; rode o mesmo '
                           'comando de novo') from None
        raise
    finally:
        key = None
    st.drop('secret.key', 'package', 'package.part')           # before any call: a lost answer leaves no key behind
    return man.get('instance')


def runner_up(api, base, base_url, name):
    """`--receive --runner-ligado`: the runner of the received instance is up; Planou closes the move."""
    now = datetime.now(timezone.utc)
    kept = [s for s in states(base) if s.move_id and s.credential() and s.info.get('base_url', base_url) == base_url
            and (parse_time(s.info.get('credential_expires_at')) or now) >= now]
    if name: kept = [s for s in kept if (s.info.get('instance') or restored_here(s.move_id)[0]) == name]
    if not kept:
        raise Fail(7, 'nenhuma mudança com credencial guardada neste computador' + (f' para {name}' if name else '')
                      + ' (já terminou ou venceu)')
    if len(kept) > 1 and not name:
        raise Fail(2, 'mais de uma mudança guardada aqui: diga a instância (agent.py <instância> --receive --runner-ligado)')
    st = kept[0]
    here = st.info.get('instance') or restored_here(st.move_id)[0]
    api.credential, api.host = st.credential(), st.info.get('host') or api.host
    try:
        post(api, st, 'runner', 'done')             # Ended: the folder is already gone; another Fail keeps it
    except Ended:
        raise
    except Fail as e:
        if str(e) != CRED_GONE: raise
        raise Fail(7, 'a credencial da mudança parou de valer (a mudança terminou na página ou o prazo acabou); a pasta '
                      'dela sai sozinha quando o prazo da credencial acabar. Confira a página do funcionário') from None
    st.remove()
    say(f'== {here}: o Planou soube que o runner está no ar; credencial da mudança apagada')
    return 0


def cli(name, rest):
    label = name or 'pacote'
    try:
        return receive(name, parse(rest))
    except Fail as e:
        print(f'receive {paths.NAME or label}: {e}', file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        print(f'receive {paths.NAME or label}: interrompido; rode o mesmo comando de novo para continuar', file=sys.stderr)
        return 130

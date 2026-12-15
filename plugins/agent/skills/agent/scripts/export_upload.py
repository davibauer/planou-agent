#!/usr/bin/env python3
"""`agent.py <instance> --export --to-key <public key> --upload <move id>`: the origin of the hosted move of an employee
(PLN1386, delivery 2 of PLN1374). The person confirmed the destination computer on the employee's page; this computer
packs the instance as `--export` does and sends the package to Planou (/v1/provisioner/moves, PLN1375), encrypted for
the destination's key: Planou, the tunnel and the server's disk only ever see ciphertext and the sealed K. The local
provisioner (move_origin.py) runs it; a person can run it too, with the move id and the key the provisioner lists.

  agent.py <inst> --export --to-key <public key> --upload <move id> [--sem-passagem]

In order (export_move.py has the format shared with the destination, export_receive.py):
  1. the move: Planou's address and the credential are the provisioner's (~/.config/agent-provisioner: config.json
     base_url and secrets/planou.env, 0600; never an argument nor the environment), so an origin on Planou's own
     computer sends through loopback. GET /v1/provisioner/moves must list the move waiting for the package (confirmed
     or uploading) with this public key; one already sent is a success with nothing to do;
  2. one export of a move at a time: a lock next to its work folder (~/.cache/agent-export/move-<id>, 0700), taken
     before anything else and let go only after the result file is written (below), so the provisioner never sees an
     export that still runs with neither the lock nor a result;
  3. a work folder that holds a whole package of this move and this key (package.gpg and package.json, written only
     after gpg ended well) is sent as it is: the same command again, or the provisioner after a restart, goes on from
     where it stopped. Otherwise the checks of `--export` (the handoff data/handoff.md of less than 4 h, or
     --sem-passagem; the inventory; a drive that did not answer stops it), the runner stopped (runner.stopped), and
     the package streamed: tarfile -> gzip -> gpg --symmetric AES256 with the passphrase of K, a K of 32 random bytes
     handed to gpg through a pipe (--passphrase-fd: never on disk nor in an argument) and sealed for the destination's
     key (crypto_box_seal) right away; K itself is dropped as soon as gpg has it. Only the ciphertext lands on disk, and
     packing stops as soon as it passes max_bytes (Moves:MaxBytes): the move fails on Planou with "mande pelo Drive";
  4. the parts, of 32 MB (AGENT_MOVE_PART_BYTES; never above part_max_bytes): PUT .../parts/<n> with X-Part-Sha256,
     one at a time; a part Planou already has with the same SHA-256 is skipped. part_busy, 429, 5xx and the network
     are tried again a few times (AGENT_MOVE_UPLOAD_RETRIES, AGENT_MOVE_UPLOAD_RETRY_S);
  5. POST .../complete with the parts, the size, the SHA-256 of the whole and the sealed K; then data/moved.json (when,
     from which host, the move, size and SHA-256) and the work folder goes.

A move that no longer waits for the package (cancelled on the page, expired, failed: 409 not_sending, move_expired,
move_changed, or the move gone) stops the export and its work folder goes; nothing is told (the provisioner turns the
runner back on when Planou lists the move as ended). A package above the limit, or one that could not be packed, is
told to Planou (POST .../failed), so the move fails and the provisioner turns the runner back on. Network failures keep
the work folder: run the same command again. Every run leaves its result in ~/.cache/agent-export/move-<id>.json
(exit code and a line of text, never a secret), which the provisioner reads.

Exit: 0 sent (or already sent); 1 instance missing; 2 usage, or the key is not the move's; 3 Planou unreachable or its
answer cut (run again: the work folder stays); 5 package (gpg, libsodium, a write error) or Planou refused it, told to
Planou; 7 runner did not stop; 8 handoff missing or old; 9 a root on a drive that did not answer; 10 the move no longer
waits for the package; 11 package above Moves:MaxBytes (told to Planou: mande pelo Drive); 12 another export of this move
is running.
"""
import fcntl, hashlib, http.client, json, os, shutil, signal, socket, subprocess, sys, tarfile, tempfile, threading, time
from datetime import datetime

import paths
import export_inventory as inv
import export_move as mv
import export_pack as xp
from export_pack import Fail
from watch_core import vault

PART_BYTES = int(os.environ.get('AGENT_MOVE_PART_BYTES') or 32 * 1024 * 1024)
RETRIES = max(1, int(os.environ.get('AGENT_MOVE_UPLOAD_RETRIES') or 5))
RETRY_S = float(os.environ.get('AGENT_MOVE_UPLOAD_RETRY_S') or 5)
HTTP_TIMEOUT = float(os.environ.get('AGENT_MOVE_HTTP_TIMEOUT_S') or 300)
SENDING = ('confirmed', 'uploading')
SENT = ('uploaded', 'restored', 'done')
GONE_CODES = ('not_sending', 'move_expired', 'move_changed', 'move_not_found', 'not_found', 'not_confirmed')
MAX_PARTS = 10000
DETAIL_MAX = 250
USAGE = 'uso: agent.py <instancia> --export --to-key <chave publica> --upload <id da mudanca> [--sem-passagem]'


class Gone(Fail):
    """The move no longer waits for the package (10): nothing to tell, the work folder goes."""
    def __init__(self, msg): super().__init__(10, msg)


class TooLarge(Fail):
    """Above Moves:MaxBytes (11). told: Planou already failed the move (its own 413 too_large)."""
    def __init__(self, max_bytes, told=False):
        super().__init__(11, f'o pacote passa de {mb(max_bytes)}: mande pelo Drive (cópia diária, agent.py {paths.NAME} '
                             '--export)')
        self.told = told


def mb(n):
    return f'{n / (1024 * 1024):.1f} MB'.replace('.', ',')


def clip(text, n=DETAIL_MAX):
    t = ' '.join(str(text).split())
    return t if len(t) <= n else t[:n - 3] + '...'


# ---------------------------------------------------------------- Planou (the provisioner's credential)

def planou():
    import provisioner as pv
    try:
        cfg = pv.load_settings()
        cred = pv.load_credential()
    except SystemExit as e:
        raise Fail(3, f'sem o provisionador conectado a este computador ({e})') from None
    return pv, pv.Planou(cfg['base_url'], cred, HTTP_TIMEOUT)


class Client:
    def __init__(self, pv, api, move_id):
        self.pv, self.api, self.move_id = pv, api, move_id

    def transient(self, e, part=False):
        if isinstance(e, self.pv.ApiError):
            return e.status >= 500 or e.status == 429 or e.code == 'part_busy' or (part and e.code == 'sha256_mismatch')
        return isinstance(e, (OSError, http.client.HTTPException, ValueError))

    def retry(self, fn, part=False):
        """fn() with a few tries on what passes (part_busy, 429, 5xx, the network). What is left goes to refused()."""
        for i in range(RETRIES):
            try:
                return fn()
            except Exception as e:                  # narrowed by transient(): anything else goes up unchanged
                if not self.transient(e, part): raise
                if i == RETRIES - 1:
                    if isinstance(e, self.pv.ApiError): raise
                    raise Fail(3, f'o Planou não respondeu ({e.__class__.__name__}): rode o mesmo comando de novo, '
                                  'que continua de onde parou') from None
            time.sleep(RETRY_S * (i + 1))

    def refused(self, e, max_bytes):
        """A Fail for an answer of Planou that did not pass."""
        if e.status == 404 or (e.status == 409 and e.code in GONE_CODES):
            return Gone(f'a mudança não espera mais o pacote ({e.code})')
        if e.status == 413 and e.code == 'too_large': return TooLarge(max_bytes, told=True)
        if e.status in (401, 403):
            return Fail(3, f'o Planou recusou a credencial deste computador ({e.status} {e.code}): confira o provisionador')
        if e.status >= 500 or e.status == 429 or e.code == 'part_busy':
            return Fail(3, f'o Planou não respondeu ({e.status} {e.code}): rode o mesmo comando de novo')
        return Fail(5, f'o Planou recusou o envio ({e.status} {e.code})')

    def move(self):
        """The move as GET /v1/provisioner/moves lists it, or None."""
        try:
            body = self.retry(self.api.moves)
        except self.pv.ApiError as e:
            if e.status == 404: raise Fail(3, 'este Planou não tem a mudança hospedada (atualize o Planou)') from None
            raise self.refused(e, 0) from None
        listed = body.get('moves') if isinstance(body, dict) else None
        if not isinstance(listed, list): raise Fail(3, 'o Planou respondeu a lista de mudanças fora do formato')
        return next((m for m in listed if isinstance(m, dict) and m.get('move_id') == self.move_id), None)

    def failed(self, detail):
        """Tells Planou the move failed here. Never raises: the provisioner reads the list again on its next pass."""
        try:
            self.api.move_failed(self.move_id, clip(detail))
            print('o Planou soube: a mudança falhou neste computador (o provisionador religa o runner)')
        except self.pv.ApiError as e:
            print(f'aviso: o Planou não registrou a falha ({e.status} {e.code}); a mudança mudou por outro pedido ou '
                  'acabou', file=sys.stderr)
        except (OSError, http.client.HTTPException, ValueError) as e:
            print(f'aviso: não consegui avisar o Planou da falha ({e.__class__.__name__})', file=sys.stderr)


# ---------------------------------------------------------------- the work folder

def take_lock(move_id):
    base = mv.upload_base()
    os.makedirs(base, mode=0o700, exist_ok=True); os.chmod(base, 0o700)
    fd = os.open(mv.upload_lock(move_id), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise Fail(12, 'outro envio desta mudança já está rodando neste computador') from None
    return fd


def drop_work(move_id):
    shutil.rmtree(mv.upload_dir(move_id), ignore_errors=True)


def staged(move_id, public_key):
    """The package already made for this move and this key (package.json written only after gpg ended well), or None."""
    d = mv.upload_dir(move_id)
    try:
        with open(os.path.join(d, 'package.json'), encoding='utf-8') as f: s = json.load(f)
        size = os.path.getsize(os.path.join(d, 'package.gpg'))
    except (OSError, ValueError):
        return None
    if not isinstance(s, dict) or s.get('move_id') != move_id or s.get('public_key') != public_key: return None
    if s.get('size') != size or not isinstance(s.get('sha256'), str) or len(s['sha256']) != 64: return None
    if not isinstance(s.get('sealed_key'), str) or not isinstance(s.get('part_bytes'), int) or s['part_bytes'] < 1: return None
    return s


def write_json(path, data):
    fd, tmp = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f: json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise


# ---------------------------------------------------------------- packing

def pack_capped(gpg, password, out_path, build, cap):
    """build(packer) streamed into gpg --symmetric with the passphrase through a pipe; gpg's output goes to out_path
    (0600) with its size and SHA-256 counted on the way, and gpg is killed as soon as it passes cap (TooLarge).
    (size, sha256, packer)."""
    r, w = os.pipe()
    try:
        p = subprocess.Popen(gpg.cmd('--passphrase-fd', str(r), *xp.GPG_SYM, '-o', '-'), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(r,))
    except OSError as e:
        os.close(r); os.close(w)
        raise Fail(5, f'não consegui rodar o gpg ({e.__class__.__name__})') from None
    os.close(r)
    try: os.write(w, password.encode() + b'\n')
    except OSError: pass
    os.close(w)
    h, box, errs = hashlib.sha256(), {'size': 0, 'over': False, 'err': None}, []

    def out():
        try:
            fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'wb') as f:
                for chunk in iter(lambda: p.stdout.read(1 << 20), b''):
                    box['size'] += len(chunk)
                    if box['size'] > cap:
                        box['over'] = True; p.kill(); break
                    h.update(chunk); f.write(chunk)
        except OSError as e:
            box['err'] = e
            try: p.kill()
            except OSError: pass

    def drain():
        try:
            for chunk in iter(lambda: p.stderr.read(4096), b''):
                if sum(map(len, errs)) < 1 << 14: errs.append(chunk)
        except (OSError, ValueError): pass

    threads = [threading.Thread(target=out, daemon=True), threading.Thread(target=drain, daemon=True)]
    for t in threads: t.start()
    err, pk = None, None
    try:
        pk = xp.Packer(p.stdin)
        build(pk)
        pk.close()
    except (OSError, ValueError, tarfile.TarError) as e:
        err = e
    try: p.stdin.close()
    except OSError: pass
    for t in threads: t.join()
    rc = p.wait()
    if box['over']: raise TooLarge(cap)
    if box['err']:
        raise Fail(5, f'falha gravando o pacote cifrado ({box["err"].__class__.__name__}: o disco está cheio?)')
    gerr = b''.join(errs).decode('utf-8', 'replace').strip()
    if err or rc != 0 or not box['size']:
        raise Fail(5, f'falha montando o pacote ({err.__class__.__name__ if err else "gpg"}: {gerr[:200] or rc})')
    return box['size'], h.hexdigest(), pk


def pack(move_id, public_key, pub_b64, cap, sem_passagem):
    """Steps 3 of the docstring: checks, runner stopped, the package in the work folder. Its package.json."""
    warn = []
    handoff = xp.handoff_state(sem_passagem)
    if not handoff['fresh']:
        warn.append('sem passagem nova (--sem-passagem): a sessão do outro computador começa sem o resumo do que estava em andamento')
    raw = xp.read_config()
    inventory = inv.inventory(raw)
    root_real, ws, mem, roots, creds = xp.plan(raw, inventory, warn)
    stop_msg = xp.stop_runner()
    print(f'runner: {stop_msg or "parado"} (marca runner.stopped gravada: nada religa o runner aqui)')
    drop_work(move_id)
    work = mv.upload_dir(move_id)
    os.makedirs(work, mode=0o700); os.chmod(work, 0o700)
    key = mv.new_key()
    sealed = mv.seal_key(key, public_key)
    password = mv.passphrase(key)
    key = None
    gpg = xp.Gpg()
    media, state = {'files': 0, 'bytes': 0}, {}
    try:
        build = xp.builder(raw, inventory, root_real, ws, mem, roots, creds, handoff, media, state, warn)
        size, sha, pk = pack_capped(gpg, password, os.path.join(work, 'package.gpg'), build, cap)
    finally:
        password = None
        gpg.close()
    if media['files']:
        warn.append(f'mídia acima de 20 MB no workspace: {media["files"]} arq., {inv.human(media["bytes"])} (não foi; copie à mão se precisar)')
    info = {'move_id': move_id, 'public_key': pub_b64, 'size': size, 'sha256': sha, 'sealed_key': sealed,
            'part_bytes': PART_BYTES, 'created': datetime.now().isoformat(timespec='seconds'),
            'handoff': handoff, 'warnings': warn,
            'counts': {k: dict(v) for k, v in pk.counts.items()}, 'repos': len(state.get('repos') or [])}
    write_json(os.path.join(work, 'package.json'), info)
    return info


# ---------------------------------------------------------------- the upload

def send(client, move, info):
    """Steps 4 and 5: the parts Planou does not have yet, then complete. (parts, sent, skipped)."""
    move_id, size = client.move_id, info['size']
    part = max(1, min(info['part_bytes'], int(move.get('part_max_bytes') or info['part_bytes'])))
    count = max(1, -(-size // part))
    if count > MAX_PARTS: raise Fail(5, f'o pacote daria {count} partes (o Planou aceita até {MAX_PARTS})')
    have = {p.get('n'): p.get('sha256') for p in move.get('parts') or [] if isinstance(p, dict)}
    sent = skipped = 0
    with open(os.path.join(mv.upload_dir(move_id), 'package.gpg'), 'rb') as f:
        for n in range(1, count + 1):
            f.seek((n - 1) * part)
            data = f.read(part)
            sha = hashlib.sha256(data).hexdigest()
            if have.get(n) == sha:
                skipped += 1
                continue
            try:
                client.retry(lambda: client.api.put_part(move_id, n, data, sha), part=True)
            except client.pv.ApiError as e:
                raise client.refused(e, move.get('max_bytes') or 0) from None
            sent += 1
            print(f'parte {n} de {count} enviada ({mb(min(n * part, size))} de {mb(size)})', flush=True)
    body = {'parts': count, 'size': size, 'sha256': info['sha256'], 'sealed_key': info['sealed_key']}
    try:
        done = client.retry(lambda: client.api.move_complete(move_id, body))
    except client.pv.ApiError as e:
        if e.status == 422 and e.code in ('sha256_mismatch', 'size_mismatch'):
            drop_work(move_id)                   # the next run packs again
            raise Fail(3, f'o Planou não conferiu o pacote inteiro ({e.code}): rode de novo, que monta um pacote novo') from None
        if e.status == 422 and e.code == 'parts_missing':
            raise Fail(3, 'o Planou ainda não tem todas as partes: rode de novo, que manda as que faltam') from None
        if e.status == 422 and e.code == 'parts_extra':
            raise Fail(5, 'o Planou tem partes de um envio anterior maior que este pacote: peça a mudança de novo na '
                          'página do funcionário') from None
        raise client.refused(e, move.get('max_bytes') or 0) from None
    if not isinstance(done, dict) or done.get('state') not in SENT:
        raise Fail(3, f'o Planou não confirmou o pacote ({(done or {}).get("state") if isinstance(done, dict) else "?"})')
    return count, sent, skipped


def upload(opts):
    move_id, pub_b64 = opts['move_id'], opts['to_key']
    public_key = mv.public_key_of(pub_b64)
    if public_key is None: raise Fail(2, USAGE)
    inv.probe_drives()                                   # before any path that may cross a link into a drive
    xp.check_instance()
    pv, api = planou()
    client = Client(pv, api, move_id)
    move = client.move()
    if move is None: raise Gone('o Planou não lista esta mudança para este computador')
    state = move.get('state')
    if state in SENT:
        drop_work(move_id)
        print(f'== mudança {move_id}: o pacote já está no Planou ({state}); nada a fazer')
        return 0
    if state not in SENDING: raise Gone(f'a mudança não espera mais o pacote ({state})')
    if mv.public_key_of(move.get('public_key')) != public_key:
        raise Fail(2, 'a chave pública não é a do computador que a pessoa confirmou nesta mudança')
    max_bytes = int(move.get('max_bytes') or 0)
    try:
        if not shutil.which('gpg'): raise Fail(5, 'gpg não instalado (sudo apt install gnupg)')
        try: vault.sodium()
        except vault.SodiumMissing: raise Fail(5, 'libsodium ausente (o cofre do plugin precisa dela)') from None
        info = staged(move_id, pub_b64)
        if info:
            print(f'== mudança {move_id}: retomando o envio do pacote já cifrado ({mb(info["size"])})')
            xp.stop_runner()                     # idempotent: a runner turned on meanwhile stops again
        else:
            info = pack(move_id, public_key, pub_b64, max_bytes or 1 << 62, opts['sem_passagem'])
        if max_bytes and info['size'] > max_bytes: raise TooLarge(max_bytes)
        count, sent, skipped = send(client, move, info)
    except Gone:
        drop_work(move_id); raise
    except TooLarge as e:
        drop_work(move_id)
        if not e.told: client.failed(str(e))
        raise
    except Fail as e:
        if e.code == 5:
            drop_work(move_id)
            client.failed(str(e))
        raise
    moved = {'when': datetime.now().isoformat(timespec='seconds'), 'from_host': socket.gethostname(), 'move_id': move_id,
             'bytes': info['size'], 'sha256': info['sha256'], 'planou': 'pacote enviado ao Planou (mudança hospedada)'}
    os.makedirs(paths.DATA_DIR, exist_ok=True)
    write_json(os.path.join(paths.DATA_DIR, 'moved.json'), moved)
    drop_work(move_id)
    L = [f'== MUDANÇA {paths.NAME}: pacote cifrado enviado ao Planou ({mb(info["size"])} em {count} partes'
         + (f'; {skipped} já estavam lá' if skipped else '') + ')']
    for label, text in (('instance', 'instância'), ('workspace', 'workspace'), ('memory', 'memória do Claude Code'),
                        ('credentials', 'credenciais de fora da instância'), ('repos', 'patches e commits sem push')):
        c = (info.get('counts') or {}).get(label)
        if c: L.append(f'  {text}: {c["files"]} arq., {inv.human(c["bytes"])}')
    for w in info.get('warnings') or []: L.append(f'aviso: {w}')
    L += ['', 'Neste computador: o runner ficou parado (runner.stopped); data/moved.json anota a saída. Se a mudança não '
              'terminar no outro computador, o provisionador religa o runner aqui.']
    print('\n'.join(L))
    return 0


def parse(rest):
    opts = {'move_id': None, 'to_key': None, 'sem_passagem': False}
    args = [a for a in rest if a != '--export']
    i = 0
    while i < len(args):
        a = args[i]
        if a in ('--to-key', '--upload') and i + 1 < len(args):
            opts['to_key' if a == '--to-key' else 'move_id'] = args[i + 1].strip(); i += 2; continue
        if a == '--sem-passagem': opts['sem_passagem'] = True; i += 1; continue
        raise Fail(2, f'{USAGE}; argumento desconhecido: {a}')
    if not opts['move_id'] or not opts['to_key']: raise Fail(2, USAGE)
    return opts


def leave_result(move_id, code, message):
    """~/.cache/agent-export/move-<id>.json: the exit code and one line for the provisioner (never a secret)."""
    if not move_id or not mv.UUID_RE.fullmatch(move_id): return
    try:
        base = mv.upload_base()
        os.makedirs(base, mode=0o700, exist_ok=True)
        write_json(mv.upload_result(move_id), {'code': code, 'message': clip(message or '', 300), 'at': time.time()})
        os.chmod(mv.upload_result(move_id), 0o600)
    except OSError:
        pass


def cli(rest):
    def stop(signum, _frame): raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stop)                  # the finally blocks run: gpg and its home go
    move_id, code, message, lock = None, 1, '', None
    try:
        opts = parse(rest)
        if not mv.UUID_RE.fullmatch(opts['move_id']): raise Fail(2, USAGE)
        move_id = opts['move_id']
        lock = take_lock(move_id)            # first: from here until the result is written, the export is seen running
        code = upload(opts)
        message = 'pacote enviado'
        return code
    except Fail as e:
        code, message = e.code, str(e)
        if e.code in (5, 7) and os.path.exists(os.path.join(paths.RUNNER_DIR or '', 'runner.stopped')):
            e = Fail(e.code, f'{e}; o runner ficou parado: o provisionador religa quando o Planou encerrar a mudança, ou '
                             f'bash {os.path.join(paths.SCRIPTS, "runner.sh")} {paths.NAME}')
        print(f'export {paths.NAME}: {e}', file=sys.stderr)
        return e.code
    except SystemExit as e:
        code, message = (e.code if isinstance(e.code, int) else 1), 'interrompido'
        raise
    finally:
        if code != 12: leave_result(move_id, code, message)
        if lock is not None: os.close(lock)          # only now: the result is there before the lock goes

"""The employee's side of Planou's credential vault (PLN1236 on Planou, PLN1253 here): the key pair, the /v1/vault calls
and opening a delivery. The value of a credential exists only in the memory of the process that asked for it.

Planou's contract (README "Cofre de credenciais", format 1, libsodium on both sides):

  key pair      X25519 (crypto_box), made on this computer; the secret key lives only in <root>/secrets/cofre.key
                (0600, folder 0700): MAGIC + 32 bytes. The NUL in MAGIC makes grep and ripgrep treat the file as binary,
                so a recursive search over a config folder never prints it. The public key is derived from it.
  fingerprint   SHA-256 of the public key, first 10 bytes, Crockford base32, 4 groups of 4 ("N8KR NXS9 7VWN 1TK2"): the
                one the employee's page shows on Planou.
  POST /v1/vault/key                         {"public_key", "host"} -> 201 new, 200 the same key again; needs the
                                             vault:key scope (only the key handed where the employee is born)
  GET  /v1/vault/credentials                 names only (vault:read)
  POST /v1/vault/credentials/{id}/delivery   {"task", "host"} -> nonce, ciphertext and this employee's envelope; every
                                             call is a delivery in Planou's log; no access, no key or unknown: 404
  open          crypto_box_seal_open(envelope) = credential id (16) + agent id (16) + DK (32), both ids checked; the value
                is crypto_aead_xchacha20poly1305_ietf_decrypt(ciphertext, nonce, DK) with the associated data
                "planou-vault:v1:{workspace_id}:{credential_id}" (lower case).
  GET  /v1/vault/inbox                       the inbox public key (vault:inbox): {"format", "workspace_id", "public_key"};
                                             404 inbox_missing until the person unlocks the vault once (PLN1254)
  POST /v1/vault/inbox                       one credential found on this computer, sealed for the inbox: name, kind,
                                             places and a keyed digest; never the value (cofre importar, PLN1270)
  inbox seal    crypto_box_seal(workspace id 16 bytes, RFC 4122 order || value in UTF-8, inbox public key)
  inbox digest  crypto_generichash(32, value, key = crypto_generichash(32, "planou-vault:inbox-digest:v1", key = the
                instance's secret key)): the same value gives the same digest from the same instance, and Planou cannot
                test guesses against it

libsodium comes from PyNaCl, else from the system's libsodium through ctypes (libsodium23 on Debian and Ubuntu,
`brew install libsodium` on macOS). PyNaCl is looked for first in a private folder per Python, outside the plugin copy
(pylib_dir(): ~/.local/share/planou/pylib/<cpython-312-linux-x86_64>), where ensure_pynacl() installs the release pinned
by hash in vault_requirements.txt (`pip install --target <folder> --only-binary=:all: --require-hashes`, never --user:
PEP 668 refuses it, and --target skips that check). The provisioner calls it when a computer has no libsodium, so the
computers that already exist get it too. Neither, and no pip: SodiumMissing, with what to install.

Never: the value in a log, an exception message, a file or an argument. Nothing here prints.
"""
import base64, ctypes, ctypes.util, hashlib, importlib, json, os, platform, re, shutil, subprocess, sys, uuid
import urllib.error, urllib.parse, urllib.request

MAGIC = b'planou-cofre-v1\x00'
SECRET_BYTES = PUBLIC_BYTES = 32
KEY_FILE = 'cofre.key'
FORMAT = 1
ENVELOPE_PAYLOAD = 64
CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
TIMEOUT_S = 20
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vault_requirements.txt')
PIP_TIMEOUT_S = 300
NO_PIP = ('sem libsodium neste computador e o python3 nao tem o pip: instale o python3-pip (ou a libsodium23) e o '
          'provisionador instala o PyNaCl fixado sozinho')


class SodiumMissing(Exception):
    """Neither PyNaCl nor a system libsodium."""


class VaultError(Exception):
    """A refusal or a failure, with Planou's status and error code. `status` 0: the network."""

    def __init__(self, status, code, message, retry_after=None):
        super().__init__(message)
        self.status, self.code, self.message, self.retry_after = status, code, message, retry_after


class OpenError(Exception):
    """The delivery did not open: an envelope sealed to another key, ids that do not match, a tampered ciphertext."""


# ---------------------------------------------------------------- libsodium

class _NaCl:
    name = 'PyNaCl'

    def __init__(self):
        import nacl.bindings as b
        self.b = b

    def keypair(self):
        pk, sk = self.b.crypto_box_keypair()
        return bytes(pk), bytes(sk)

    def public_key(self, sk):
        return bytes(self.b.crypto_scalarmult_base(bytes(sk)))

    def seal(self, msg, pk):
        return bytes(self.b.crypto_box_seal(bytes(msg), bytes(pk)))

    def seal_open(self, box, pk, sk):
        try: return bytes(self.b.crypto_box_seal_open(bytes(box), bytes(pk), bytes(sk)))
        except Exception: raise OpenError('envelope') from None

    def aead_encrypt(self, msg, ad, nonce, key):
        return bytes(self.b.crypto_aead_xchacha20poly1305_ietf_encrypt(bytes(msg), ad, bytes(nonce), bytes(key)))

    def aead_decrypt(self, box, ad, nonce, key):
        try: return bytes(self.b.crypto_aead_xchacha20poly1305_ietf_decrypt(bytes(box), ad, bytes(nonce), bytes(key)))
        except Exception: raise OpenError('ciphertext') from None

    def generichash(self, msg, key, size=32):
        return bytes(self.b.crypto_generichash_blake2b_salt_personal(bytes(msg), digest_size=size, key=bytes(key)))


class _CSodium:
    name = 'libsodium'
    SEALBYTES, ABYTES, NPUBBYTES = 48, 16, 24

    def __init__(self, path):
        self.l = ctypes.CDLL(path)
        if self.l.sodium_init() < 0: raise OSError('sodium_init')
        u8p, ull = ctypes.c_char_p, ctypes.c_ulonglong
        self.l.crypto_box_seal_open.argtypes = [u8p, u8p, ull, u8p, u8p]
        self.l.crypto_box_seal.argtypes = [u8p, u8p, ull, u8p]
        self.l.crypto_aead_xchacha20poly1305_ietf_decrypt.argtypes = [
            u8p, ctypes.POINTER(ull), ctypes.c_void_p, u8p, ull, u8p, ull, u8p, u8p]
        self.l.crypto_aead_xchacha20poly1305_ietf_encrypt.argtypes = [
            u8p, ctypes.POINTER(ull), u8p, ull, u8p, ull, ctypes.c_void_p, u8p, u8p]
        self.l.crypto_generichash.argtypes = [u8p, ctypes.c_size_t, u8p, ull, u8p, ctypes.c_size_t]

    def keypair(self):
        pk, sk = ctypes.create_string_buffer(32), ctypes.create_string_buffer(32)
        if self.l.crypto_box_keypair(pk, sk) != 0: raise OSError('crypto_box_keypair')
        return pk.raw, sk.raw

    def public_key(self, sk):
        pk = ctypes.create_string_buffer(32)
        if self.l.crypto_scalarmult_base(pk, bytes(sk)) != 0: raise OSError('crypto_scalarmult_base')
        return pk.raw

    def seal(self, msg, pk):
        out = ctypes.create_string_buffer(len(msg) + self.SEALBYTES)
        if self.l.crypto_box_seal(out, bytes(msg), len(msg), bytes(pk)) != 0: raise OSError('crypto_box_seal')
        return out.raw

    def seal_open(self, box, pk, sk):
        if len(box) < self.SEALBYTES: raise OpenError('envelope')
        out = ctypes.create_string_buffer(len(box) - self.SEALBYTES)
        if self.l.crypto_box_seal_open(out, bytes(box), len(box), bytes(pk), bytes(sk)) != 0: raise OpenError('envelope')
        return out.raw

    def aead_encrypt(self, msg, ad, nonce, key):
        out, n = ctypes.create_string_buffer(len(msg) + self.ABYTES), ctypes.c_ulonglong(0)
        ad = ad or b''
        if self.l.crypto_aead_xchacha20poly1305_ietf_encrypt(out, ctypes.byref(n), bytes(msg), len(msg), ad, len(ad), None,
                                                             bytes(nonce), bytes(key)) != 0: raise OSError('aead')
        return out.raw[:n.value]

    def aead_decrypt(self, box, ad, nonce, key):
        if len(box) < self.ABYTES or len(nonce) != self.NPUBBYTES: raise OpenError('ciphertext')
        out, n = ctypes.create_string_buffer(len(box) - self.ABYTES or 1), ctypes.c_ulonglong(0)
        ad = ad or b''
        if self.l.crypto_aead_xchacha20poly1305_ietf_decrypt(out, ctypes.byref(n), None, bytes(box), len(box), ad, len(ad),
                                                             bytes(nonce), bytes(key)) != 0: raise OpenError('ciphertext')
        return out.raw[:n.value]

    def generichash(self, msg, key, size=32):
        out = ctypes.create_string_buffer(size)
        if self.l.crypto_generichash(out, size, bytes(msg), len(msg), bytes(key), len(key)) != 0: raise OSError('generichash')
        return out.raw


_BACKEND = []


def _testing(name):
    """A test knob, read only under WATCH_CORE_TEST=1 (never on a real computer)."""
    return os.environ.get(name) if os.environ.get('WATCH_CORE_TEST') == '1' else None


def python_tag():
    """The private folder's name for this Python: cache tag, platform and machine (cffi has one wheel per CPython)."""
    return f'{sys.implementation.cache_tag}-{sys.platform}-{platform.machine().lower() or "unknown"}'


def pylib_dir():
    """Where the pinned PyNaCl of this Python lives: outside the plugin copy (an update swaps that folder whole)."""
    base = os.environ.get('XDG_DATA_HOME') or os.path.join(os.path.expanduser('~'), '.local', 'share')
    return os.path.join(base, 'planou', 'pylib', python_tag())


def _use_pylib():
    d = pylib_dir()
    if os.path.isdir(d) and d not in sys.path: sys.path.insert(0, d)
    return d


def _forget_nacl():
    for m in [m for m in sys.modules if m == 'nacl' or m.startswith('nacl.')]: sys.modules.pop(m, None)


def sodium(prefer=None):
    """The libsodium in use: PyNaCl (the private folder first), else the system's through ctypes. `prefer` ('nacl' or
    'ctypes') is for the tests."""
    if prefer is None and _BACKEND: return _BACKEND[0]
    d, only_pylib = _use_pylib(), bool(_testing('PLANOU_VAULT_ONLY_PYLIB'))
    found = None
    if prefer in (None, 'nacl'):
        try:
            found = _NaCl()
            if only_pylib and not os.path.abspath(getattr(sys.modules.get('nacl'), '__file__', None) or '/').startswith(d + os.sep):
                _forget_nacl(); found = None             # the test of a computer without libsodium: only ours counts
        except ImportError:
            _forget_nacl(); found = None
    if found is None and prefer in (None, 'ctypes') and not only_pylib:
        path = os.environ.get('PLANOU_LIBSODIUM') or ctypes.util.find_library('sodium')
        if path:
            try: found = _CSodium(path)
            except OSError: found = None
    if found is None:
        raise SodiumMissing(f'libsodium nao encontrada: o provisionador instala o PyNaCl fixado em {d} (precisa do pip: '
                            'apt install python3-pip); ou instale a libsodium do sistema (apt install libsodium23; '
                            'brew install libsodium)')
    if prefer is None: _BACKEND.append(found)
    return found


def pip_command():
    """`python -m pip` of this Python. Under WATCH_CORE_TEST=1 only the tests' fake pip (PLANOU_VAULT_PIP), else none:
    a test never reaches the network."""
    if os.environ.get('WATCH_CORE_TEST') == '1':
        knob = os.environ.get('PLANOU_VAULT_PIP')
        return knob.split() if knob else [os.path.join(os.sep, 'nonexistent', 'pip-in-tests')]
    return [sys.executable, '-m', 'pip']


def _pip_env():
    """pip without the person's settings that would break --target (PIP_USER, PIP_REQUIRE_VIRTUALENV, PIP_TARGET...)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('PIP_')}
    env['PIP_DISABLE_PIP_VERSION_CHECK'] = env['PIP_NO_INPUT'] = '1'
    return env


def _last_line(text):
    lines = [' '.join(l.split()) for l in (text or '').splitlines() if l.strip()]
    return (lines[-1] if lines else '')[:200]


def ensure_pynacl(timeout=PIP_TIMEOUT_S):
    """libsodium for this Python, installing the pinned PyNaCl into pylib_dir() when there is none. (state, detail):
    ('ok', None) already here; ('installed', folder); ('no_pip', why); ('failed', why). Never raises, never --user.
    Installed in a sibling folder and renamed into place, so a half-done install is never picked up."""
    try:
        sodium(); return 'ok', None
    except SodiumMissing:
        pass
    target, pip, env = pylib_dir(), pip_command(), _pip_env()
    try:
        ok = subprocess.run(pip + ['--version'], capture_output=True, text=True, timeout=60, env=env).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok: return 'no_pip', NO_PIP
    tmp = f'{target}.{os.getpid()}.tmp'
    try:
        os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)
        r = subprocess.run(pip + ['install', '--isolated', '--target', tmp, '--only-binary=:all:', '--require-hashes',
                                  '--no-input', '--disable-pip-version-check', '--no-warn-script-location',
                                  '-r', REQUIREMENTS], capture_output=True, text=True, timeout=timeout, env=env)
        if r.returncode != 0:
            return 'failed', f'pip falhou ({r.returncode}): {_last_line(r.stderr) or _last_line(r.stdout)}'
        if os.path.isdir(target): shutil.rmtree(target, ignore_errors=True)    # one that did not load before
        try: os.rename(tmp, target)
        except OSError: pass                             # another process won the race: its folder stays
    except subprocess.TimeoutExpired:
        return 'failed', f'pip demorou mais de {timeout} s'
    except OSError as e:
        return 'failed', f'{type(e).__name__}: {e.strerror or e}'
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    importlib.invalidate_caches()
    _forget_nacl()
    try:
        sodium(); return 'installed', target
    except SodiumMissing:
        return 'failed', f'o PyNaCl instalado em {target} nao carregou'


# ---------------------------------------------------------------- the key pair

def b64(data): return base64.b64encode(bytes(data)).decode('ascii')


def unb64(text, size=None, what='base64'):
    try: raw = base64.b64decode(str(text or ''), validate=True)
    except (ValueError, TypeError): raise OpenError(what) from None
    if size is not None and len(raw) != size: raise OpenError(what)
    return raw


def fingerprint(public_key):
    """SHA-256 of the public key, first 10 bytes in Crockford base32 (16 characters), groups of 4: Planou's."""
    bits, buf, out = 0, 0, []
    for byte in hashlib.sha256(bytes(public_key)).digest()[:10]:
        buf = ((buf << 8) | byte) & 0xffff
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append(CROCKFORD[(buf >> bits) & 31])
    text = ''.join(out)
    return ' '.join(text[i:i + 4] for i in range(0, len(text), 4))


def key_path(root):
    return os.path.join(root, 'secrets', KEY_FILE)


def _read_secret(path):
    with open(path, 'rb') as f:
        raw = f.read(len(MAGIC) + SECRET_BYTES + 1)
    if len(raw) != len(MAGIC) + SECRET_BYTES or not raw.startswith(MAGIC):
        raise OpenError(f'{path}: arquivo da chave do cofre em formato inesperado')
    return raw[len(MAGIC):]


def load(root):
    """(public key, secret key) of the instance, or None when it has no vault key yet."""
    p = key_path(root)
    if not os.path.isfile(p): return None
    sk = _read_secret(p)
    return sodium().public_key(sk), sk


def _fsync_dir(d):
    """The new name of the key survives a crash right after (the file itself was fsynced before the link)."""
    try:
        fd = os.open(d, os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    except OSError:
        pass


def load_or_create(root):
    """(public key, secret key, created). Never replaces a key that exists: a new public key on Planou drops every
    envelope of the employee. Made in a temporary file and linked into place, so two processes racing (the provisioner
    and `cofre key`) end with one key and the loser reads the winner's."""
    if not os.path.isdir(root): raise FileNotFoundError(f'instancia sem pasta: {root}')
    have = load(root)
    if have: return have[0], have[1], False
    d = os.path.dirname(key_path(root))
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    pk, sk = sodium().keypair()
    tmp = os.path.join(d, f'.{KEY_FILE}.{os.getpid()}.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(MAGIC + sk)
            f.flush(); os.fsync(f.fileno())
        try:
            os.link(tmp, key_path(root))
        except FileExistsError:
            pk2, sk2 = load(root)
            return pk2, sk2, False
    finally:
        try: os.unlink(tmp)
        except OSError: pass
    _fsync_dir(d)
    return pk, sk, True


# ---------------------------------------------------------------- /v1/vault

class Client:
    """The /v1/vault routes with an agent key (pl_ag_...). `opener`: the provisioner passes its proxy-less one."""

    def __init__(self, base_url, agent_key, opener=None, user_agent='planou-agent-vault', timeout=TIMEOUT_S):
        if not base_url: raise VaultError(0, 'no_base_url', 'sem o endereco do Planou (planou.base_url)')
        if not agent_key: raise VaultError(0, 'no_key', 'sem a chave do agente (secrets/planou.env)')
        self.base, self._key, self.timeout, self.ua = base_url.rstrip('/'), agent_key, timeout, user_agent
        self._open = opener or urllib.request.urlopen

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header('Authorization', 'Bearer ' + self._key)
        req.add_header('Accept', 'application/json')
        req.add_header('User-Agent', self.ua)
        if data is not None: req.add_header('Content-Type', 'application/json')
        try:
            with self._open(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            code, msg, retry = 'http', e.reason, None
            try: retry = max(0, min(int((e.headers or {}).get('Retry-After') or ''), 3600))
            except (TypeError, ValueError): retry = None
            try:
                err = (json.loads(e.read() or b'{}') or {}).get('error') or {}
                code, msg = str(err.get('code') or code), str(err.get('message') or msg)
            except (ValueError, AttributeError, OSError):
                pass
            raise VaultError(e.code, re.sub(r'[^a-z0-9_]', '', code.lower())[:40] or 'http', msg[:300], retry) from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise VaultError(0, 'network', f'sem resposta do Planou ({type(e).__name__})') from None

    def register(self, public_key, host):
        status, body = self._call('POST', '/vault/key', {'public_key': b64(public_key), 'host': host})
        body = body if isinstance(body, dict) else {}
        body['created'] = status == 201
        return body

    def credentials(self):
        _, body = self._call('GET', '/vault/credentials')
        return body if isinstance(body, dict) else {}

    def deliver(self, credential, task=None, host=None):
        _, body = self._call('POST', f'/vault/credentials/{urllib.parse.quote(str(credential), safe="")}/delivery',
                             {'task': (str(task)[:40] if task else None), 'host': host})
        if not isinstance(body, dict): raise VaultError(0, 'shape', 'entrega fora do formato')
        return body

    def inbox_key(self):
        _, body = self._call('GET', '/vault/inbox')
        if not isinstance(body, dict): raise VaultError(0, 'shape', 'caixa de entrada fora do formato')
        return body

    def inbox_send(self, item):
        """(status, answer) of POST /v1/vault/inbox; `item` carries the seal and the digest, never the value."""
        status, body = self._call('POST', '/vault/inbox', item)
        return status, (body if isinstance(body, dict) else {})


def register(root, client, host):
    """Makes the key pair when the instance has none and registers its public key (the same key again changes nothing).
    The answer of Planou plus `local_fingerprint`, `created_key` and `matches` (Planou's fingerprint is ours)."""
    pk, _sk, created = load_or_create(root)
    res = client.register(pk, host)
    res['local_fingerprint'] = fingerprint(pk)
    res['created_key'] = created
    res['matches'] = res.get('fingerprint') == res['local_fingerprint']
    return res


def _same_id(raw, text):
    try: return raw == uuid.UUID(str(text)).bytes
    except (ValueError, TypeError, AttributeError): return False


def open_delivery(d, public_key, secret_key, box=None):
    """The value of a delivery, as bytes. Checks the format, the two ids bound in the envelope and the AEAD."""
    s = box or sodium()
    if d.get('format') != FORMAT: raise OpenError(f'formato de entrega desconhecido: {d.get("format")!r}')
    payload = s.seal_open(unb64(d.get('envelope'), what='envelope'), public_key, secret_key)
    if len(payload) != ENVELOPE_PAYLOAD or not _same_id(payload[:16], d.get('credential_id')) \
            or not _same_id(payload[16:32], d.get('agent_id')):
        raise OpenError('o envelope nao e desta credencial ou deste funcionario')
    ad = f'planou-vault:v1:{str(d.get("workspace_id")).lower()}:{str(d.get("credential_id")).lower()}'.encode()
    return s.aead_decrypt(unb64(d.get('ciphertext'), what='ciphertext'), ad, unb64(d.get('nonce'), 24, 'nonce'), payload[32:])


# ---------------------------------------------------------------- inbox (PLN1254 on Planou, PLN1270 here)

INBOX_DIGEST_CONTEXT = b'planou-vault:inbox-digest:v1'
INBOX_VALUE_MAX = 64 * 1024


def inbox_digest_key(secret_key, box=None):
    """The key of the inbox digests: derived from the instance's secret key, so it never leaves this computer."""
    return (box or sodium()).generichash(INBOX_DIGEST_CONTEXT, secret_key)


def inbox_digest(value, digest_key, box=None):
    """32 opaque bytes that join the same value found in two places (a keyed hash: Planou cannot test guesses)."""
    return (box or sodium()).generichash(value, digest_key)


def seal_for_inbox(value, workspace_id, public_key, box=None):
    """crypto_box_seal(workspace id, 16 bytes in RFC 4122 order || value, inbox public key): what the owner's browser opens."""
    return (box or sodium()).seal(uuid.UUID(str(workspace_id)).bytes + bytes(value), public_key)

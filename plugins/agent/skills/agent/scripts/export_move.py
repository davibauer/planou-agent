#!/usr/bin/env python3
"""The format shared by both ends of the hosted move of an employee (PLN1374, Planou's /v1/move, PLN1375): the origin
(delivery 2: `--export --to-key <pub> --upload <move>`) and the destination (delivery 3: `--receive`, export_receive.py).

  - the destination makes an ephemeral X25519 pair (new_pair) and sends the public key in the claim;
  - the origin draws K (new_key, 32 bytes), packs the instance with the same tar | gzip | gpg --symmetric AES256 of
    `--export` (export_pack.py), giving gpg passphrase(K) through a file descriptor (K is never on disk), and seals K
    for the destination's public key (seal_key: crypto_box_seal, 80 bytes, base64: the `sealed_key` of Planou);
  - the destination opens K (open_key: crypto_box_seal_open) and decrypts with the same passphrase(K);
  - both sides show the 3 words of the public key (words), the same ones Planou's page shows (MoveWords in the API:
    SHA-256 of the 32 raw bytes, bytes 0, 1 and 2 index the list below).

libsodium comes from watch_core/vault.py (PyNaCl or the system's), as for the credential vault.
"""
import base64, fcntl, hashlib, os, re

from watch_core import vault

KEY_BYTES = 32
SEALED_BYTES = KEY_BYTES + 48        # crypto_box_SEALBYTES
UUID_RE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')

# Planou's MoveWords.List (src/Planou.Api/Domain/MoveEntities.cs), in the same order: the page shows these.
WORDS = (
    "abacate", "abelha", "abobora", "acucar", "agulha", "alface", "algodao", "alho",
    "ameixa", "amora", "ancora", "anel", "anzol", "apito", "arara", "areia",
    "arroz", "atum", "aveia", "avestruz", "azeite", "baleia", "balde", "bambu",
    "banana", "barco", "batata", "bengala", "berimbau", "bezerro", "bico", "bigode",
    "biscoito", "bola", "bolo", "bolsa", "boneca", "bota", "botao", "brisa",
    "cabide", "cabra", "cacau", "cacto", "cadeira", "caderno", "cafe", "caixa",
    "caju", "calda", "camelo", "caneca", "canela", "caneta", "canoa", "capim",
    "caracol", "carroca", "carta", "casaco", "castelo", "cavalo", "cebola", "cenoura",
    "cereja", "cesta", "chave", "chinelo", "chuva", "cidade", "cinema", "cipo",
    "cobra", "coco", "coelho", "colher", "cometa", "concha", "copo", "corda",
    "corneta", "coruja", "couve", "coxinha", "cravo", "dado", "dedal", "dente",
    "doce", "duna", "elefante", "ervilha", "escada", "escova", "espada", "esquilo",
    "estrela", "faca", "farol", "feijao", "ferro", "figo", "fivela", "flauta",
    "flor", "floresta", "foca", "fogo", "foguete", "folha", "formiga", "forno",
    "fruta", "funil", "gaivota", "galo", "garfo", "gato", "gaveta", "gelo",
    "girafa", "goiaba", "golfinho", "gota", "grama", "grilo", "harpa", "horta",
    "ilha", "iogurte", "jabuti", "jacare", "jangada", "janela", "jarra", "joia",
    "kiwi", "lago", "lagosta", "lampada", "lancha", "lapis", "laranja", "leite",
    "leque", "limao", "lince", "lobo", "lontra", "lua", "luva", "maca",
    "manga", "mapa", "mar", "marreco", "martelo", "mel", "melancia", "mesa",
    "milho", "mochila", "moeda", "morango", "mosca", "nabo", "navio", "neve",
    "ninho", "noz", "nuvem", "oceano", "olho", "onda", "onca", "orelha",
    "ostra", "ovelha", "ovo", "palha", "panela", "papel", "pato", "pavao",
    "peixe", "pena", "pente", "pera", "peteca", "piano", "pimenta", "pipa",
    "pipoca", "pirata", "planeta", "pneu", "polvo", "pombo", "ponte", "porta",
    "prato", "praia", "pulga", "queijo", "quiabo", "radio", "raposa", "rato",
    "regua", "relogio", "remo", "rio", "roda", "rosa", "sabao", "sacola",
    "salsa", "sapato", "sapo", "selo", "serra", "sino", "sofa", "sol",
    "sopa", "tambor", "tatu", "teia", "telha", "tesoura", "tigre", "tijolo",
    "tinta", "toalha", "tomate", "trator", "trem", "trigo", "trompete", "tucano",
    "tulipa", "urso", "uva", "vaso", "vela", "vento", "vidro", "viola",
    "violino", "vulcao", "xadrez", "zebra", "abajur", "bacia", "cupim", "dragao",
)
assert len(WORDS) == 256


class SealedKeyError(Exception):
    """The sealed key does not open with this pair (sealed for another key, or damaged)."""


def words(public_key):
    """The 3 words of a public key (its 32 raw bytes)."""
    h = hashlib.sha256(bytes(public_key)).digest()
    return [WORDS[h[0]], WORDS[h[1]], WORDS[h[2]]]


def new_pair():
    """(public, secret): an ephemeral X25519 pair, 32 bytes each."""
    return vault.sodium().keypair()


def new_key():
    """K: 32 random bytes (the origin)."""
    return os.urandom(KEY_BYTES)


def seal_key(key, public_key):
    """K sealed for the destination's public key, base64 (Planou's `sealed_key`)."""
    if len(key) != KEY_BYTES: raise ValueError('K precisa de 32 bytes')
    return vault.b64(vault.sodium().seal(bytes(key), bytes(public_key)))


def open_key(sealed_b64, public_key, secret_key):
    """K from Planou's `sealed_key`; SealedKeyError when it does not open with this pair."""
    try:
        box = vault.unb64(sealed_b64, SEALED_BYTES, 'sealed_key')
        key = vault.sodium().seal_open(box, bytes(public_key), bytes(secret_key))
    except vault.OpenError:
        raise SealedKeyError('sealed_key') from None
    if len(key) != KEY_BYTES: raise SealedKeyError('sealed_key')
    return key


def passphrase(key):
    """The gpg passphrase of a move package: K in standard base64 (44 ASCII characters, one line). It goes to gpg only
    through --passphrase-fd, never to disk nor to an argument."""
    if len(key) != KEY_BYTES: raise ValueError('K precisa de 32 bytes')
    return base64.b64encode(bytes(key)).decode('ascii')


def normalize_code(typed):
    """Planou's JoinCodeFormat.Normalize: upper case, without spaces and hyphens; None when it is not a PLN code."""
    s = ''.join(c for c in str(typed or '') if c not in ' -').upper()
    return s if s.startswith('PLN') and len(s) > 3 else None


def code_digest(base_url, code):
    """A local name for the code (the folder of a claim not answered yet); never the code itself."""
    return hashlib.sha256(f'{base_url}\n{normalize_code(code) or ""}'.encode()).hexdigest()[:24]


def public_key_of(text):
    """The 32 raw bytes of a public key in base64 (the destination's, as Planou lists it); None when it is not one."""
    try: raw = base64.b64decode(str(text or '').strip(), validate=True)
    except ValueError: return None
    return raw if len(raw) == KEY_BYTES else None


# The origin's upload (export_upload.py), as the provisioner sees it (move_origin.py): one folder per move under the
# export's work folder, a lock held while the export runs and the result it leaves when it ends. Only ciphertext and the
# sealed K live there (never K, never a clear file).

def upload_base():
    return os.path.join(os.path.expanduser(os.environ.get('XDG_CACHE_HOME') or '~/.cache'), 'agent-export')


def upload_dir(move_id): return os.path.join(upload_base(), f'move-{move_id}')
def upload_lock(move_id): return os.path.join(upload_base(), f'move-{move_id}.lock')
def upload_result(move_id): return os.path.join(upload_base(), f'move-{move_id}.json')


def upload_running(move_id):
    """True while an export holds the move's lock (it is taken for the whole run and goes with the process)."""
    try: fd = os.open(upload_lock(move_id), os.O_RDONLY)
    except OSError: return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)

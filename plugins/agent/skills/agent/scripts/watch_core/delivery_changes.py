"""What changed in a delivery, file by file (Planou PLN1181): the `changes` of the progress with in_review or handoff.

The worker writes one line per file in a text file, `<path><TAB><one sentence for the person>` (pt-BR, up to 120
characters: cut with an ellipsis); the plugin reads the patch of each path from the local diff
(`git -C <repo> diff <base>...<head> -- <path>`, head HEAD by default, so only what is committed counts) and applies the
contract before anything leaves the machine. `<repo>` may be any folder of the repository (its top level is used) and
`<head>` a branch: the session can deliver after the worker removed its worktree (`--repo <repository> --head <branch>`),
and the brief asks for the file in the common git dir (planou-changes/<branch>.tsv), which outlives the worktree.


- a binary stays out without a warning: `-\t-` in --numstat, a NUL in the patch (git only looks at the first 8 KB), or
  an extension Planou drops (BINARY_EXTENSIONS, the same list as the server's: screenshots, PDFs, fonts, archives...);
  a path not in the diff stays out with a warning;
- the patch goes from its first `@@`; over 400 lines or 32 KB only its size goes (`lines_total`);
- at most 50 files (the warning says how many stayed out), and the whole list within 256 KB: the largest patches give
  way to their size first, as the server does;
- a line with no path, no sentence or a path over 500 UTF-16 units stays out with a warning (each one is a 422 of the
  whole progress).

Confidentiality (the level in force): "minimum" sends no `changes` at all; "title" sends path, sentence and size but
never the patch (the diff is the repository's content, like the body of an item, which only goes up under "detail");
"detail" sends the patch too. A list with nothing left is not sent: `[]` would clear the one Planou keeps.
"""
import os, subprocess

MAX_FILES = 50
SUMMARY_MAX = 120               # UTF-16 units, as Planou counts (C# string.Length)
PATH_MAX = 500                  # UTF-16 units too
PATCH_MAX_LINES = 400
PATCH_MAX_BYTES = 32 * 1024
TOTAL_MAX_BYTES = 256 * 1024
DEFAULT_BASE = 'origin/main'
DEFAULT_HEAD = 'HEAD'
STATES = ('in_review', 'handoff')
GIT_TIMEOUT = 60
# What Planou drops by extension (DeliveryChanges.BinaryExtensions, case-insensitive): mirrored so that a list made only
# of these never reaches the server, which would keep null and clear the list it had.
BINARY_EXTENSIONS = frozenset((
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.bmp', '.ico', '.heic', '.tif', '.tiff',
    '.pdf', '.zip', '.gz', '.tgz', '.7z', '.rar', '.jar', '.dll', '.exe', '.so', '.dylib', '.bin',
    '.woff', '.woff2', '.ttf', '.otf', '.eot', '.mp3', '.mp4', '.mov', '.webm', '.wav', '.ogg',
))


class ChangesError(Exception):
    """The list could not be built at all (no file, no repository, base unknown): the delivery goes without it."""


def _utf16(text):
    return sum(2 if ord(c) > 0xFFFF else 1 for c in text)


def _extension(path):
    """The extension as .NET's Path.GetExtension reads it: from the last dot of the file name, empty when the dot ends
    it (so `.png` alone is an extension, unlike os.path.splitext)."""
    name = path.rsplit('/', 1)[-1]                  # Planou runs on Linux: only / separates
    at = name.rfind('.')
    return name[at:].lower() if 0 <= at < len(name) - 1 else ''


def _clip(text, limit):
    if _utf16(text) <= limit: return text
    cut = text[:limit - 1]
    while _utf16(cut) > limit - 1: cut = cut[:-1]
    return cut.rstrip() + '…'


def read_list(path):
    """([(path, summary)], warnings) from the worker's file. Blank lines and lines starting with # are skipped."""
    try:
        with open(os.path.expanduser(path), encoding='utf-8', errors='replace') as f:
            raw = f.read()
    except OSError as e:
        raise ChangesError(f'--changes: nao li {path} ({e.strerror or e})') from None
    rows, warns, seen = [], [], set()
    for n, line in enumerate(raw.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'): continue
        if '\t' not in line:
            warns.append(f'linha {n} sem TAB entre o caminho e a frase: fora da lista')
            continue
        p, summary = line.split('\t', 1)
        p = p.strip().replace('\0', '')
        if p.startswith('./'): p = p[2:]
        summary = ' '.join(summary.replace('\0', ' ').split())
        if not p or not summary:
            warns.append(f'linha {n} sem {"caminho" if not p else "frase"}: fora da lista')
            continue
        if _utf16(p) > PATH_MAX:
            warns.append(f'linha {n}: caminho com mais de {PATH_MAX} caracteres, fora da lista')
            continue
        if p in seen:
            warns.append(f'{p} repetido: vale a primeira linha')
            continue
        seen.add(p)
        rows.append((p, _clip(summary, SUMMARY_MAX)))
    return rows, warns


def _git(repo, *args):
    cmd = ['git', '--literal-pathspecs', '-c', 'core.quotepath=off', '-C', repo, *args]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise ChangesError(f'git falhou ({type(e).__name__})') from None
    if r.returncode != 0:
        err = r.stderr.decode('utf-8', 'replace').strip().splitlines()
        raise ChangesError(f'git {args[0]} falhou: {err[-1] if err else r.returncode}')
    return r.stdout


def numstat(repo, base, head=DEFAULT_HEAD):
    """{path: binary?} of `base...head` (no rename detection: each path on its own)."""
    out = _git(repo, 'diff', '--numstat', '-z', '--no-renames', f'{base}...{head}')
    files = {}
    for entry in out.split(b'\0'):
        parts = entry.split(b'\t', 2)
        if len(parts) != 3: continue
        files[parts[2].decode('utf-8', 'replace')] = parts[0] == b'-' and parts[1] == b'-'
    return files


def patch_of(repo, base, path, head=DEFAULT_HEAD):
    """The file's unified diff from its first @@, normalized as Planou counts it; None without a hunk (mode only, empty
    file); False with a NUL (binary)."""
    raw = _git(repo, 'diff', '--no-renames', '--no-color', '--no-ext-diff', f'{base}...{head}', '--', path)
    if b'\0' in raw: return False
    text = raw.decode('utf-8', 'replace').replace('\r\n', '\n')
    at = text.find('\n@@')
    if text.startswith('@@'): at = -1
    elif at < 0: return None
    patch = text[at + 1:].rstrip('\n')
    return patch or None


def lines_of(patch):
    return patch.count('\n') + 1


def build(list_path, repo=None, base=None, head=None):
    """(changes, warnings): the list of the worker's file with the patch of each path, within the contract; changes is
    None when nothing is left. Raises ChangesError when it cannot be built at all."""
    base, head = base or DEFAULT_BASE, head or DEFAULT_HEAD
    rows, warns = read_list(list_path)
    if not rows:
        warns.append('nenhuma linha valida no arquivo do que mudou')
        return None, warns
    # the paths are from the root: a pathspec is read from the folder git runs in, so run it at the top level
    repo = _git(os.path.abspath(os.path.expanduser(repo or os.getcwd())), 'rev-parse', '--show-toplevel')
    repo = repo.decode('utf-8', 'replace').strip()
    in_diff = numstat(repo, base, head)
    out = []
    for p, summary in rows:
        if p not in in_diff:
            warns.append(f'{p} nao aparece no diff {base}...{head}: fora da lista')
            continue
        if in_diff[p] or _extension(p) in BINARY_EXTENSIONS: continue   # binary: no lines to read (Planou drops it too)
        patch = patch_of(repo, base, p, head)
        if patch is False: continue                               # a NUL in the text: binary after all
        item = {'path': p, 'summary': summary}
        if patch is not None:
            n = lines_of(patch)
            if n > PATCH_MAX_LINES or len(patch.encode('utf-8')) > PATCH_MAX_BYTES: item['lines_total'] = n
            else: item['patch'] = patch
        out.append(item)
    if len(out) > MAX_FILES:
        warns.append(f'{len(out) - MAX_FILES} arquivo(s) ficaram de fora (no maximo {MAX_FILES} por entrega)')
        out = out[:MAX_FILES]
    if not out:
        warns.append('nada da lista ficou: o campo nao vai (a lista guardada no Planou fica como estava)')
        return None, warns
    return out, warns


def _bytes(c):
    return sum(len((c.get(k) or '').encode('utf-8')) for k in ('path', 'summary', 'patch'))


def for_level(changes, level):
    """The list to send under the confidentiality `level`: None under minimum (or nothing to send); under title no patch,
    only its size; under detail the patches, the largest ones cut to their size while the list goes over 256 KB."""
    if not changes or level == 'minimum': return None
    out = []
    for c in changes:
        item = {'path': c['path'], 'summary': c['summary']}
        patch, lines = c.get('patch'), c.get('lines_total')
        if patch and level != 'detail': lines, patch = lines if lines is not None else lines_of(patch), None
        if patch: item['patch'] = patch
        if lines is not None: item['lines_total'] = lines
        out.append(item)
    total = sum(_bytes(c) for c in out)
    while total > TOTAL_MAX_BYTES:
        big = max((c for c in out if c.get('patch')), key=lambda c: len(c['patch'].encode('utf-8')), default=None)
        if big is None: break
        total -= len(big['patch'].encode('utf-8'))
        big['lines_total'] = lines_of(big.pop('patch'))
    return out


def refused(e):
    """A Planou older than the field, or one refusing it (400/422 naming `changes`, or naming nothing)."""
    fields = getattr(e, 'fields', None) or []
    return getattr(e, 'status', None) in (400, 422) and (not fields or any(str(f).startswith('changes') for f in fields))

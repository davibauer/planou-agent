"""Turn Planou on for this computer: the one place that writes "planou.enabled" (and the address when there is none) in
~/.config/watch-core/config.json (PLN1417).

The runner talks to Planou only with "planou.enabled": true there (watch_core.planou.active()) and reads the address
only from "planou.base_url" there (watch_core.planou.configure()). A computer that joins Planou on purpose had neither:
the one-time code of the join (`provisioner.py pair`, and the provisioner creating an employee the page asked for) and
the move of an employee (`agent.py --receive`) call ensure(), so the new employee talks to Planou without anyone
editing the file by hand.

Rules:
  - only what is missing is written: "enabled" absent becomes true, "base_url" absent or empty becomes `base_url`;
  - "enabled" already written with any value is kept as it is: false on purpose stays false (said in the lines);
  - an address already there is kept, except a loopback one (localhost, 127.x, ::1: e.g. the origin's own Planou,
    brought by a restored package) when the caller's is not: that one is replaced, and said with the old and the new;
    another address that is not loopback stays, with one line naming both and how to change it. A caller with a
    loopback address (the provisioner on the server's own port) never replaces anything. Loopback is "localhost" or a
    loopback IP, any case; an address that does not read is not loopback (and never stops "enabled" from being written).
    `authoritative=True` (the move of `--receive`, as export_vault.base_url does there, PLN1416): the caller's address
    replaces any other one, said with the old and the new;
  - a config.json that does not read as an object, or a "planou" that is not an object, is never rewritten;
  - never raises: every outcome is a line in pt-BR for the caller's output (none when there is nothing to say).

The switch is the computer's: it holds for every agent here that has a "planou" block and its key.

From a script (the join of Planou after a restore, which goes through none of the calls above):
  python3 <skill agent>/scripts/watch_core/planou_on.py [--base-url URL]     the lines on stdout; exit 0 when Planou is on or was left off on purpose
    ("enabled": false kept), 1 when it could not be turned on (unreadable file, a failure), 2 for a wrong use
"""
import ipaddress, json, os, sys, urllib.parse

if __name__ == '__main__':      # run as a file: the scripts folder, so that `watch_core` imports
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_core import config   # noqa: E402

FILE_LABEL = 'watch-core deste computador'


def ensure(base_url=None, authoritative=False):
    """Lines (pt-BR) about what was written or kept. `base_url`: Planou's /v1 address this computer used to join, or
    None when the caller does not know one it can trust (then only "enabled" may be written). `authoritative`: the
    address is the one this computer must use whatever is written (the move of `--receive`: the employee came through
    it), so another one is replaced, never kept with a warning."""
    return run(base_url, authoritative)[0]


def run(base_url=None, authoritative=False):
    """What ensure() does, plus whether Planou was left off by a failure: (lines, ok). ok is False only when the file
    did not read or something raised; "enabled": false kept on purpose is ok (the person's choice). Never raises."""
    try:
        return _ensure((base_url or '').strip().rstrip('/') or None, authoritative)
    except Exception as e:               # this is a convenience on top of a join or a move: it never breaks them
        return [f'não consegui ligar o Planou no {FILE_LABEL} ({type(e).__name__}): ponha "planou": {{"enabled": true, '
                f'"base_url": "{base_url or "<endereço>/v1"}"}} em {config.path("CONFIG")}'], False


def _host(url):
    """The host of an address, lower case and without a final dot; '' when the address does not read."""
    try: return (urllib.parse.urlsplit(url or '').hostname or '').lower().rstrip('.')
    except ValueError: return ''


def is_loopback(url):
    """True only for an address on this computer: "localhost" or a loopback IP (127.0.0.0/8, ::1, ::ffff:127.x), any
    case. A name that only starts with 127 (127.example.test) is not one; an address that does not read is not one."""
    host = _host(url)
    if host == 'localhost': return True
    try: ip = ipaddress.ip_address(host)
    except ValueError: return False
    return ip.is_loopback or bool(getattr(ip, 'ipv4_mapped', None) and ip.ipv4_mapped.is_loopback)


def _same(a, b):
    """The same address, with the scheme and the host in any case."""
    try:
        ua, ub = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
        return (ua.scheme.lower(), ua.netloc.lower(), ua.path.rstrip('/')) == (ub.scheme.lower(), ub.netloc.lower(), ub.path.rstrip('/'))
    except ValueError:
        return a == b


def _ensure(url, authoritative=False):
    p = config.path('CONFIG')
    cfg = {}
    if os.path.lexists(p):
        try:
            with open(p, encoding='utf-8') as f: cfg = json.load(f)
        except (OSError, ValueError): cfg = None
        if not isinstance(cfg, dict) or not isinstance(cfg.get('planou', {}), dict):
            return [f'{p} ilegível: o Planou não foi ligado neste computador; corrija o arquivo e ponha nele "planou": '
                    f'{{"enabled": true, "base_url": "{url or "<endereço>/v1"}"}}'], False
    pl = cfg.get('planou') or {}
    lines, changed = [], False
    if 'enabled' not in pl:
        pl['enabled'] = True
        changed = True
        lines.append(f'Planou ligado no {FILE_LABEL} ("planou.enabled": true): vale para todos os agentes daqui que têm '
                     'o bloco "planou" e a chave')
    elif not pl['enabled']:
        lines.append(f'"planou.enabled": {json.dumps(pl["enabled"])} escrito no {FILE_LABEL}: mantido; nenhum agente daqui '
                     f'fala com o Planou até ele virar true em {p}')
    have = pl.get('base_url').strip().rstrip('/') if isinstance(pl.get('base_url'), str) else ''
    if url and not have:
        pl['base_url'] = url
        changed = True
        lines.append(f'endereço do Planou gravado em "planou.base_url" do {FILE_LABEL}: {url}')
    elif url and not _same(have, url) and (authoritative or not is_loopback(url)):
        if authoritative or is_loopback(have):   # the move's address; or the origin's own Planou, from a package: dead here
            pl['base_url'] = url
            changed = True
            lines.append(f'endereço do Planou no {FILE_LABEL} trocado: era {have}'
                         + (' (endereço local)' if is_loopback(have) else '')
                         + f', agora {url}' + (' (o desta mudança)' if authoritative else '')
                         + '; vale para todos os agentes deste computador')
        else:
            lines.append(f'o {FILE_LABEL} fala com {have}, não com {url} (o deste computador ao entrar no Planou): '
                         f'mantido; para trocar, ponha "base_url": "{url}" no bloco "planou" de {p}')
    elif not url and not pl.get('base_url') and pl.get('enabled') is True:
        lines.append(f'o {FILE_LABEL} não tem o endereço do Planou ("planou.base_url"): os agentes daqui só falam com o '
                     f'Planou depois dele, em {p}')
    if not changed: return lines, True
    cfg['planou'] = pl
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    tmp = f'{p}.planou-on-{os.getpid()}'
    mode = (os.stat(p).st_mode & 0o777) if os.path.exists(p) else 0o600
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2); f.write('\n')
        os.chmod(tmp, mode)
        os.replace(tmp, p)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise
    config._cache = None
    return lines, True


def main(argv):
    url = None
    if argv[:1] == ['--base-url'] and len(argv) == 2: url = argv[1]
    elif len(argv) == 1 and argv[0].startswith('--base-url='): url = argv[0].split('=', 1)[1]
    elif argv:
        print('uso: planou_on.py [--base-url URL]', file=sys.stderr)
        return 2
    lines, ok = run(url)
    for line in lines: print(line)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

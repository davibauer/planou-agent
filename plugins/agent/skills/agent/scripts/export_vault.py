#!/usr/bin/env python3
"""The vault of Planou in `--export` and `--restore` (PLN1280): a restored employee keeps reading its credentials.

What travels: secrets/cofre.key (the employee's X25519 secret key) and secrets/planou.env (the agent key) are files of
the instance folder, so they go inside the package like every other secret, under gpg AES256 with the passphrase of the
daily copy, never in clear outside it. What did not travel before this: Planou's address ("planou.base_url" lives in
~/.config/watch-core/config.json, which is of the computer). manifest() puts it in the manifest inside the package.

restore_step(), after the instance is in place, never fails the restore:
  0. secrets/ back to 0700 and every file in it to 0600, whatever the package said;
  1. "planou.base_url" written to the watch-core config of this computer when it has none (nothing else: Planou stays
     off for the runner under --sem-planou; only `cofre` uses it). Under `--receive` (PLN1416) the address that command
     talked to wins instead: it is proven from this computer, while the package's is the origin's and may be a loopback
     one (the origin was Planou's own computer). It is written when this computer has none or another one (loopback or
     not), the old one named in the output, since every agent of this computer reads it; the vault check below uses it.
     "planou.enabled" is never written here: `--receive` turns it on before the restore when missing (and writes the
     address first, so this step finds it and says nothing; watch_core/planou_on.py, PLN1417); an "enabled" written
     false stays, and the output says the runner stays off;
  2. path A, the key came: its fingerprint (local) is compared with the one Planou has, and the credentials the employee
     may use are listed by name. Same fingerprint = `cofre list` and `cofre run` work as before, nothing sealed again.
     Another fingerprint on Planou = the key changed after this package: reported, nothing changed here nor there;
  3. the key did not come: no pair is made and nothing is sent to Planou (a new key drops the accesses of the computer
     that still has the old one, so it is never the restore's own choice). One read (GET) tells which accesses a new
     key would drop, and the output says how to go on: a newer package or daily copy that has the key, or a new key
     on purpose (--cofre-chave-nova, `cofre key`);
  4. path B, only with --cofre-chave-nova (the package's key, when it came, goes to departed/, never deleted): a new
     pair is made and registered (what `cofre key` does, watch_core/vault_rekey.py). Planou drops the accesses sealed
     for the old key: the names that fell are listed, with where the person gives them again, and an alert on Planou
     carries the list. Planou is asked first (a read): without an answer no pair is made, the package's key stays and
     the command to run later is printed. A refusal (4xx) of the new key puts the package's key back. An answer lost
     in the middle of the registration (network, timeout, 5xx) may hide a key that did go in: the new pair stays, the
     package's key stays in departed/ and the output sends to `cofre list`;
  --sem-cofre: steps 0 and 1 only, no call to Planou (a rehearsal of a package on a computer that is not its new home).

Never prints, logs or hashes the key file or a value: names and fingerprints only.
"""
import json, os, re, socket, stat, urllib.parse

import paths
from watch_core import vault, vault_rekey

wc = paths.wc
URL_RE = re.compile(r'https?://[^\s"\'<>]{1,300}')
LOOPBACK = {'127.0.0.1', 'localhost', '::1'}


def manifest():
    """What the package's inner manifest says about the vault: Planou's address and whether the two files exist."""
    root = paths.ROOT
    url = wc.get('planou.base_url')
    return {'vault': {'base_url': url if isinstance(url, str) and URL_RE.fullmatch(url) else None,
                      'key': os.path.isfile(vault.key_path(root)),
                      'agent_key': os.path.isfile(os.path.join(root, 'secrets', 'planou.env'))}}


def secure(root):
    """secrets/ 0700 and its files 0600 (links untouched); how many modes changed."""
    top, n = os.path.join(root, 'secrets'), 0
    if not os.path.isdir(top) or os.path.islink(top): return 0
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            if stat.S_IMODE(os.lstat(d).st_mode) != 0o700: os.chmod(d, 0o700); n += 1
            entries = list(os.scandir(d))
        except OSError: continue
        for e in entries:
            try:
                if e.is_symlink(): continue
                if e.is_dir(follow_symlinks=False): stack.append(e.path)
                elif e.is_file(follow_symlinks=False) and stat.S_IMODE(e.stat(follow_symlinks=False).st_mode) != 0o600:
                    os.chmod(e.path, 0o600); n += 1
            except OSError: continue
    return n


def agent_key(root):
    try:
        with open(os.path.join(root, 'secrets', 'planou.env')) as f:
            for line in f:
                if line.strip().startswith('PLANOU_AGENT_KEY='):
                    return line.split('=', 1)[1].strip().strip('"\'') or None
    except OSError:
        return None
    return None


def loopback(url):
    try: return urllib.parse.urlsplit(url).hostname in LOOPBACK
    except ValueError: return False


def same(a, b):
    return isinstance(a, str) and isinstance(b, str) and a.strip().rstrip('/') == b.strip().rstrip('/')


def _write(url):
    """Writes "planou.base_url" in this computer's watch-core config. None, or the line saying why it was not written."""
    p = wc.path('CONFIG')
    cfg = {}
    if os.path.lexists(p):
        try:
            with open(p, encoding='utf-8') as f: cfg = json.load(f)
        except (OSError, ValueError): cfg = None
        if not isinstance(cfg, dict) or not isinstance(cfg.get('planou', {}), dict):
            return f'{p} ilegível: o endereço do Planou ({url}) não foi gravado; o `cofre` precisa de "planou.base_url" nele'
    cfg.setdefault('planou', {})['base_url'] = url
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    tmp = f'{p}.restore-{os.getpid()}'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f: json.dump(cfg, f, ensure_ascii=False, indent=2); f.write('\n')
    os.replace(tmp, p)
    wc._cache = None
    return None


def base_url(man, base=None):
    """(Planou's address for this computer, a note when it was written or could not be). `base`: the address `--receive`
    talked to (normalized, with /v1); None for `--restore`, where only an empty place takes the package's."""
    have = wc.get('planou.base_url')
    vb = man.get('vault') if isinstance(man.get('vault'), dict) else {}
    pkg = (vb.get('base_url') or '').strip() if isinstance(vb.get('base_url'), str) else ''
    if base:
        if same(have, base): return have, None
        why = _write(base)
        if why: return base, why.replace('o `cofre` precisa', 'o runner e o `cofre` precisam')
        if not (isinstance(have, str) and have.strip()):
            return base, (f'endereço do Planou desta mudança ({base}) gravado em "planou.base_url" do watch-core deste '
                          'computador' + (f'; o do pacote ({pkg}) é o do computador de origem' if pkg and not same(pkg, base) else ''))
        return base, (f'endereço do Planou trocado em "planou.base_url" do watch-core deste computador: era {have}'
                      + (' (endereço local)' if loopback(have) else '') + f', agora {base} (o desta mudança); vale para '
                      'todos os agentes deste computador')
    if have: return have, None
    if not URL_RE.fullmatch(pkg): return None, None
    why = _write(pkg)
    if why: return pkg, why
    return pkg, f'endereço do Planou do pacote ({pkg}) gravado em "planou.base_url" do watch-core deste computador (só o `cofre` usa; o Planou segue desligado para o runner)'


def _marker(root, fingerprint):
    """The provisioner's marker keeps the fingerprint it registered: the new one, when the marker has it."""
    p = os.path.join(root, 'data', 'provisioned.json')
    try:
        with open(p, encoding='utf-8') as f: m = json.load(f)
        if not isinstance(m.get('vault'), dict) or not m['vault'].get('fingerprint'): return
        m['vault']['fingerprint'] = fingerprint
        tmp = f'{p}.restore-{os.getpid()}'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f: json.dump(m, f, indent=1); f.write('\n')
        os.replace(tmp, p)
    except (OSError, ValueError, AttributeError):
        pass


def _show(creds):
    return [f'    {c["slug"]}  {c["name"]}' for c in creds]


def _same_key(name, root, client, L):
    pk, _sk = vault.load(root)
    local = vault.fingerprint(pk)
    L.append(f'  chave do cofre do pacote no lugar (secrets/cofre.key, 0600), impressão digital {local}')
    try:
        remote, creds = vault_rekey.granted(client)
    except vault.VaultError as e:
        L.append(f'  não consegui conferir com o Planou ({e.message}): confira depois com `cofre --agent {name} list`')
        return
    if remote == local:
        L.append(f'  igual à do Planou: {len(creds)} credencial(is) liberada(s), sem selar de novo'
                 + ('' if creds else ' (a pessoa ainda não deu nenhuma a este funcionário)'))
        L.extend(_show(creds))
    elif not remote:
        L.append(f'  o Planou não tem chave do cofre registrada para este funcionário: `cofre --agent {name} key` registra esta '
                 '(sem chave registrada não há acesso dado, nada se perde)')
    else:
        L.append(f'  DIFERENTE da do Planou ({remote}): a chave foi trocada depois deste pacote. Nada foi mudado. Use um '
                 f'pacote mais novo, ou `cofre --agent {name} key` para registrar esta (derruba os acessos dados à outra)')


def _no_key(name, client, L):
    """The key did not come and no new one was asked: nothing made, nothing registered; one read tells what is at stake."""
    L.append('  a chave do cofre não veio no pacote: nenhuma chave nova foi feita nem registrada, nada mudou no Planou')
    n = None
    try:
        remote, creds = vault_rekey.granted(client)
    except vault.VaultError as e:
        L.append(f'  não consegui conferir com o Planou ({e.message})')
    else:
        if not remote:
            L.append(f'  o Planou não tem chave do cofre registrada para este funcionário: `cofre --agent {name} key` registra '
                     'a primeira (sem chave registrada não há acesso dado, nada se perde)')
            return
        n = len(creds)
        L.append(f'  o Planou tem a chave {remote}, de outro computador ou de um pacote mais novo, com {n} credencial(is) '
                 'liberada(s)' + (', que seguem valendo para quem tem essa chave:' if creds else ''))
        L.extend(_show(creds))
    L.append('  para seguir: restaure um pacote ou a cópia diária mais nova que tenha secrets/cofre.key (os acessos continuam)')
    L.append(f'  ou faça uma chave nova de propósito: este --restore com --cofre-chave-nova, ou `cofre --agent {name} key`. '
             f'Os dois derrubam {f"os {n} acesso(s) acima" if n else "os acessos dados à chave que o Planou tem"}, e a '
             f'pessoa dá de novo em {vault_rekey.WHERE}')


def _new_key(name, root, client, L, set_aside, why):
    key = vault.key_path(root)
    aside, had, before = None, os.path.lexists(key), []
    try:
        _fp, before = vault_rekey.granted(client)   # Planou answers before a pair is made or the package's key leaves its place
    except vault.VaultError as e:
        if not (e.status in (403, 404)):
            L.append(f'  {why}; sem resposta do Planou ({e.message}): nada mudou no Planou, '
                     + ('a chave do pacote ficou no lugar. Para trocar depois: guarde secrets/cofre.key em outro lugar e rode '
                        if had else 'nenhuma chave foi feita. Quando ele responder: ')
                     + f'`cofre --agent {name} key` (registra, lista os acessos que caírem e abre o alerta)')
            return
    if had: aside = set_aside(key)
    try:
        res = vault_rekey.register(root, client, socket.gethostname()[:255], name)
    except (vault.VaultError, vault.OpenError, OSError) as e:
        msg = getattr(e, 'message', None) or str(e)
        if isinstance(e, vault.VaultError) and not 400 <= e.status < 500:
            # network, timeout or 5xx: the POST may have reached Planou, so the new pair stays (putting the package's key
            # back would leave this computer with a key Planou no longer knows)
            L.append(f'  {why}; a resposta do Planou ao registro se perdeu ({msg}): não dá para saber se a chave nova entrou. '
                     'O par novo ficou em secrets/cofre.key' + (f' e a chave do pacote em {aside}' if aside else ''))
            L.append(f'  confira com `cofre --agent {name} list` (chave local e no Planou). Iguais: a chave nova entrou e os '
                     f'acessos dados à antiga caíram, a pessoa dá de novo em {vault_rekey.WHERE}. Diferentes: '
                     f'`cofre --agent {name} key` registra, lista o que cair e abre o alerta')
            if before:                          # a later `cofre key` on a key that went in tells no names: tell them now
                L.append('  se a chave nova entrou, caíram estas (nenhum alerta foi aberto no Planou: avise a pessoa):')
                L.extend(_show(before))
            return
        if aside:                               # refused (4xx) or never sent: the package's key comes back
            try: os.replace(aside, key); aside = None
            except OSError: pass
        if isinstance(e, vault.VaultError) and e.status == 403 and e.code == 'forbidden_scope':
            L.append('  esta chave do agente não registra a chave do cofre (falta o escopo vault:key): gere uma chave nova '
                     f'na tela Time (Gerar chave nova) e rode `cofre --agent {name} key`')
        else:
            L.append(f'  {why}; o Planou não registrou a chave nova ({msg}). Nada mudou no Planou. '
                     f'Quando ele responder: `cofre --agent {name} key` (registra, lista os acessos que caírem e abre o alerta)')
        if aside: L.append(f'  a chave do pacote ficou em {aside}')
        return
    if not res['matches']:
        L.append(f'  a impressão digital do Planou ({res.get("fingerprint")}) difere da local ({res["local_fingerprint"]}): '
                 'não use o cofre e avise a pessoa')
        return
    L.append(f'  {why}: par novo feito neste computador e registrado no Planou, impressão digital {res["local_fingerprint"]} '
             '(confira com a ficha do funcionário)')
    if aside: L.append(f'  a chave do pacote foi guardada em {aside} (não abre mais nada depois da troca)')
    changed = vault_rekey.lines(res, name)
    L.extend(f'  {x}' for x in changed)
    if not changed: L.append('  o Planou não tinha chave nem acesso deste funcionário: nada a dar de novo')
    _marker(root, res['local_fingerprint'])


def restore_step(name, root, man, mode='auto', set_aside=None, base=None):
    """The lines of the restore's report about the vault. mode: 'auto' (the key that came is checked; none came: nothing
    made nor registered), 'new' (--cofre-chave-nova: a new pair, the only way to one) or 'off' (no call to Planou).
    set_aside(path) moves the package's key out and returns where it went. base: the address `--receive` talked to."""
    L = ['-- cofre do Planou:']
    try:
        n = secure(root)
        if n: L.append(f'  permissões de secrets/ corrigidas ({n}): pasta 0700, arquivos 0600')
        url, note = base_url(man, base)
        if note: L.append(f'  {note}')
        if base and wc.get('planou.enabled') is not True:
            L.append('  aviso: "planou.enabled" não está ligado no watch-core deste computador: o runner não fala com o '
                     f'Planou até ele ser true em {wc.path("CONFIG")}')
        has_key = os.path.isfile(vault.key_path(root))
        if mode == 'off':
            L.append('  --sem-cofre: nada conferido nem mudado no Planou; a chave do cofre '
                     + ('veio no pacote e está no lugar' if has_key else
                        'não veio e nenhuma foi feita (um pacote mais novo com a chave mantém os acessos; --cofre-chave-nova '
                        f'ou `cofre --agent {name} key` fazem uma nova e derrubam os acessos dados à antiga)'))
            return L
        akey = agent_key(root)
        if not akey or not url:
            L.append(f'  sem {"a chave do agente (secrets/planou.env)" if not akey else "o endereço do Planou (planou.base_url)"}: '
                     'o cofre fica para quando o funcionário for ligado ao Planou'
                     + (' (a chave do cofre veio no pacote)' if has_key else ''))
            return L
        client = vault.Client(url, akey, user_agent='planou-agent/restore')
        if not has_key and mode == 'auto':      # never a new key by itself: only --cofre-chave-nova makes one
            _no_key(name, client, L)
            return L
        st, why = vault.ensure_pynacl()
        if st not in ('ok', 'installed'):
            L.append(f'  sem libsodium neste computador ({why}): instale python3-pip ou libsodium23 e rode '
                     + (f'`cofre --agent {name} list`' if mode == 'auto' else
                        f'`cofre --agent {name} key` (a chave nova pedida não foi feita; ela derruba os acessos dados à antiga)'))
            return L
        if mode == 'auto': _same_key(name, root, client, L)
        else:
            _new_key(name, root, client, L, set_aside or (lambda p: p),
                     'chave nova pedida (--cofre-chave-nova)' + ('' if has_key else '; a chave do cofre não veio no pacote'))
    except Exception as e:                      # the vault never fails a restore
        L.append(f'  não terminei a conferência do cofre ({type(e).__name__}): rode `cofre --agent {name} list`')
    return L

#!/usr/bin/env python3
"""`agent.py <instance> --export --dry [--json]`: what taking the instance to another computer needs (PLN1212, delivery 2
of "take an employee to another computer"). Read only: it writes nothing (git runs with --no-optional-locks, so not even
the index is refreshed) and never reads a secret: files under secrets/, credential files cited by the config, the gh,
az and aws caches and the work-inbox profile are only stat'ed (name and size). Config values are printed only when
they are paths; a value under "vpn" or under a credential-looking key that is not an existing path (a base64 key may
start with "/") shows its key only (secret_like). A remote URL loses its user:password part.

Groups (the same dict feeds the text for the person and --json, which delivery 3, the real export, reuses):
  config        the instance folder (config, instructions, data, secrets by name and size, local behaviors and
                adapters); cache/ is counted and marked as not going
  credentials   files outside the folder that the config cites (token_file and the like, also on a /mnt/<drive>), the machine
                credentials the instance uses (~/.git-credentials, gh, az, aws, kube, work-inbox profile) and what needs
                a new login on the other computer (cookie or browser sources, az, aws sso, Claude Code)
  desktop       the workspace (a link is followed), the Claude Code memory of the session cwd (a link is followed),
                the transcripts (counted, not going) and the repositories of session.cwd and repos[].path with remote,
                branch, commit, uncommitted changes and worktrees
  vpn           the keys (never the values) of the config's "vpn" block when there is one, and the file and line of
                CONTEXT.md and instructions.md that name a VPN, with the matched word only (never the line)
  pinned        absolute paths tied to this machine (the HOME, /mnt/<drive>/Users/<user>, other /mnt/<drive>) in the
                config and in the local scripts, which the restore will have to change
  dependencies  the system packages and environments the instance uses, which never go in the package (export_deps.py,
                PLN1234): commands cited by the config, the texts, the enabled behaviors and the adapters, with path,
                origin and version; Python venvs with their packages; .NET SDKs; Playwright browsers

Windows drives (/mnt/<x>) are probed once, each in a child process with a deadline; a drive that does not answer is
left out (a warning line says so) and nothing on it is touched, not even through a link: every exists/isdir/isfile
goes through resolve() (s_exists, s_isdir, s_isfile) and every folder listing through entries(), which never follows
a link (os.walk would stat each one). Folder sizes have a time budget (each walk and all of them together): past it
the size is marked partial.

Exit 0 whenever it could take the inventory (config errors become a warning line); 1 when the instance does not exist.
"""
import fnmatch, glob, json, os, re, stat, subprocess, sys, time

import paths

WALK_S = float(os.environ.get('AGENT_EXPORT_WALK_S') or 30)     # time budget of each folder walk (slow drives)
TOTAL_S = float(os.environ.get('AGENT_EXPORT_TOTAL_S') or 120)  # and of all the walks together; past it: partial sizes
_END = [None]                                                   # monotonic end of the whole inventory (inventory())
DRIVES = '/mnt/?'                                               # Windows drives under WSL, probed once (probe_drives)
STUCK = set()                                                   # the drives that did not answer: nothing on them is touched
PROBE_S = float(os.environ.get('AGENT_DRIVE_PROBE_S') or 5)
GIT_S = 60
MEDIA_MIN = 20 * 1024 * 1024        # workspace files above this are media: counted, not packed (table 1.3)
TEXT_MAX = 1024 * 1024              # local script larger than this is not scanned for pinned paths
CRED_KEY = re.compile(r'token|credenc|cred|secret|cookie|session|auth|senha|password|passwd|key|psk|\.env$|gh_config_dir|google_dir', re.I)
VPN_WORDS = re.compile(r'\bvpn\b|wireguard|netskope|forticlient|fortitoken|openvpn|tailscale|globalprotect|anyconnect', re.I)
SCAN_EXT = ('.py', '.sh', '.md', '.json', '.txt', '.toml', '.yaml', '.yml', '.ps1', '.cfg', '.ini')
AZ_SOURCES = {'ado_pipelines', 'teams', 'teams_presenca', 'outlook_email', 'outlook_calendar', 'ms365'}
GIT_CRED_SOURCES = {'ado', 'ado_prs', 'ado_workitems', 'ado_pipelines', 'gitlab'}
GH_SOURCES = {'github', 'product_github'}
DESKTOP_KEYS = ('workspace', 'session.cwd')       # handled in the desktop group, never as a cited credential


# ---------------------------------------------------------------- helpers

def home():
    return os.path.expanduser('~')


def human(n):
    """Bytes in pt-BR (comma as the decimal mark)."""
    if n is None: return '?'
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return (f'{n} {unit}' if unit == 'B' else f'{n:.1f} {unit}'.replace('.', ','))
        n /= 1024.0
    return f'{n:.1f} TB'.replace('.', ',')


def show(p):
    """A path for the person: ~ for the HOME."""
    if not p: return p
    h = home()
    return '~' + p[len(h):] if p == h or p.startswith(h + os.sep) else p


def probe_drives():
    """Lists each /mnt/<x> drive in a child process, all at once, for up to PROBE_S. A drive whose child did not finish
    goes into STUCK (the child gets a SIGKILL and is never waited for; nothing is written). After this, no call here
    touches a path on a stuck drive: resolve() follows links by reading them, never by stat'ing the drive."""
    kids = []
    for d in sorted(glob.glob(DRIVES)):
        try:
            kids.append((d, subprocess.Popen([sys.executable, '-c', 'import os,sys\ntry: os.listdir(sys.argv[1])\nexcept OSError: pass', d],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=True, cwd='/')))
        except OSError:
            pass
    end = time.monotonic() + PROBE_S
    while kids and time.monotonic() < end and any(k.poll() is None for _, k in kids): time.sleep(0.02)
    for d, k in kids:
        if k.poll() is None:
            STUCK.add(d)
            try: k.kill()
            except OSError: pass


def _on_stuck(p):
    return any(p == d or p.startswith(d + '/') for d in STUCK)


def resolve(path):
    """os.path.realpath, or None when the path (or a link on the way) reaches a stuck drive. With no stuck drive it is
    realpath itself; with one, links are followed component by component with readlink, and nothing past a stuck
    drive is touched."""
    p = os.path.abspath(path)
    if not STUCK: return os.path.realpath(p)
    for _ in range(40):                                  # at most 40 links on the way (a loop ends here)
        if _on_stuck(p): return None
        parts, cur = p.split('/')[1:], ''
        for i, part in enumerate(parts):
            cur += '/' + part
            if _on_stuck(cur): return None
            if os.path.islink(cur):
                t = os.readlink(cur)
                p = os.path.normpath(os.path.join(os.path.dirname(cur), t, *parts[i + 1:]))
                break
        else:
            return p
    return None


def s_exists(p):
    """os.path.exists through resolve(): False on a stuck drive (the resolved path has no link left to follow)."""
    r = resolve(p)
    return r is not None and os.path.exists(r)


def s_isdir(p):
    r = resolve(p)
    return r is not None and os.path.isdir(r)


def s_isfile(p):
    r = resolve(p)
    return r is not None and os.path.isfile(r)


def entries(top, end=None, prune=(), state=None):
    """(entry, lstat) of the files and links under `top` (already resolved), never following a link: os.scandir with
    follow_symlinks=False everywhere (os.walk stats every entry, links included, before followlinks or a prune of
    `dirs` applies, and a stat through a link into a stuck drive hangs). `prune`: folder names left out; past `end`
    (monotonic) it stops and sets state['partial']."""
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it: found = list(it)
        except OSError:
            continue
        for k, e in enumerate(sorted(found, key=lambda x: x.name)):
            if end is not None and k % 256 == 255 and time.monotonic() > end: break
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name not in prune: stack.append(e.path)
                    continue
                yield e, e.stat(follow_symlinks=False)
            except OSError:
                continue
        if end is not None and time.monotonic() > end:
            if state is not None: state['partial'] = True
            return


def walk(path, media=False):
    """{'bytes', 'files', 'partial', 'stuck', 'media_files', 'media_bytes'} of a file or folder; a link at the top is
    followed, links inside are not (counted as nothing). Past its budget (WALK_S, and what is left of TOTAL_S) the
    sizes are partial."""
    out = {'bytes': 0, 'files': 0, 'partial': False, 'stuck': False}
    if media: out.update(media_files=0, media_bytes=0)
    real = resolve(path)
    if real is None:
        out.update(partial=True, stuck=True); return out
    if not os.path.exists(real): return None                # real has no link left: nothing here follows one
    if os.path.isfile(real):
        try: out.update(bytes=os.path.getsize(real), files=1)
        except OSError: pass
        return out
    end = time.monotonic() + WALK_S
    if _END[0] is not None: end = min(end, _END[0])
    for e, st in entries(real, end, state=out):
        if not stat.S_ISREG(st.st_mode): continue                  # links inside are not followed
        out['files'] += 1
        if media and st.st_size > MEDIA_MIN:
            out['media_files'] += 1; out['media_bytes'] += st.st_size
        else:
            out['bytes'] += st.st_size
    return out


def link_info(path):
    """{'path', 'link_to'}: link_to is the real place when the path or one of its parents is a link."""
    real = resolve(path)
    return {'path': path, 'link_to': real if real and real != os.path.abspath(path) else None, 'stuck': real is None}


def inside(p, base):
    if not p or not base: return False
    p, base = resolve(p), resolve(base)
    if p is None or base is None: return False
    return p == base or p.startswith(base.rstrip(os.sep) + os.sep)


def mask_url(url):
    """https://user:token@host/x -> https://***@host/x (a remote URL never shows its credential)."""
    return re.sub(r'^([a-z][a-z0-9+.-]*://)[^/@\s]+@', r'\1***@', url or '', flags=re.I)


def clean_url(url):
    """A remote URL without its credential, to clone from (PLN1214): https://user:token@host/x -> https://host/x (an
    http(s) URL loses the whole user part: a lone token is a credential too); ssh://git@host/x keeps a plain user, only a
    user:password goes."""
    url = (url or '').strip()
    if re.match(r'https?://', url, re.I): return re.sub(r'^(https?://)[^/@\s]+@', r'\1', url, flags=re.I)
    return re.sub(r'^([a-z][a-z0-9+.-]*://)[^/@\s:]+:[^/@\s]*@', r'\1', url, flags=re.I)


def slug(path):
    """Claude Code's project folder name for a cwd (team.sh: /a/b.c_d -> -a-b-c-d)."""
    return re.sub(r'[^A-Za-z0-9]', '-', path)


def session_cwd(raw):
    s = raw.get('session') if isinstance(raw.get('session'), dict) else {}
    cwd = os.path.expanduser(s['cwd'] if isinstance(s.get('cwd'), str) and s['cwd'].strip() else '~')
    return cwd.rstrip('/') if len(cwd) > 1 else cwd


def strings(v, key=''):
    """(key path, text) of every string in a JSON value."""
    if isinstance(v, str): yield key, v
    elif isinstance(v, dict):
        for k, x in v.items(): yield from strings(x, f'{key}.{k}' if key else str(k))
    elif isinstance(v, list):
        for i, x in enumerate(v): yield from strings(x, f'{key}[{i}]')


def expand(p):
    return paths.expand(p.strip()) if p.strip().startswith(('~', '/')) else None


def source_types(raw):
    out = set()
    for e in raw.get('sources') or []:
        if isinstance(e, dict) and isinstance(e.get('type') or e.get('tipo'), str): out.add(e.get('type') or e.get('tipo'))
    return out


def local_texts():
    """(path, text) of the instance's own scripts and texts: config/ (json and md), adapters/, behaviors/. Never
    secrets/, data/ or cache/."""
    for base in (paths.CONFIG_DIR, paths.ADAPTERS_DIR, paths.LOCAL_BEHAVIORS):
        if not base or not s_isdir(base): continue
        real = resolve(base)
        for e, st in entries(real, prune=('__pycache__', '.git')):
            if not e.name.endswith(SCAN_EXT) or not stat.S_ISREG(st.st_mode) or st.st_size > TEXT_MAX: continue
            p = os.path.join(base, os.path.relpath(e.path, real))
            try:
                with open(e.path, encoding='utf-8', errors='replace') as fh: yield p, fh.read()
            except OSError: continue


def git(repo, *args):
    """stdout of a read-only git command, None on error or past GIT_S. A child past its deadline gets a SIGKILL and is
    never waited for (subprocess.run waits after the kill, and a child stuck on a drive never ends)."""
    try:
        child = subprocess.Popen(['git', '--no-optional-locks', '-C', repo, *args], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True, start_new_session=True,
                                 env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0'})
    except OSError:
        return None
    try:
        out, _ = child.communicate(timeout=GIT_S)
    except subprocess.TimeoutExpired:
        try: child.kill()
        except OSError: pass
        return None
    return out if child.returncode == 0 else None


def _read(p):
    """First line of a small file through resolve(); None on a stuck drive or when missing."""
    if not s_isfile(p): return None
    try:
        with open(resolve(p), encoding='utf-8', errors='replace') as fh: return fh.readline().strip()
    except OSError:
        return None


def git_dirs(repo):
    """(gitdir, commondir) of a working tree, read from the files (`.git` as a folder or as a "gitdir:" file, and
    `commondir`); 'stuck' when one of them sits on a stuck drive, None when it is not a git working tree."""
    dot = os.path.join(repo, '.git')
    if resolve(dot) is None: return 'stuck'
    if s_isdir(dot): gd = resolve(dot)
    else:
        line = _read(dot) or ''
        if not line.startswith('gitdir:'): return None
        gd = os.path.join(repo, line[len('gitdir:'):].strip())
        if resolve(gd) is None: return 'stuck'
        gd = resolve(gd)
    common = _read(os.path.join(gd, 'commondir'))
    cd = resolve(os.path.join(gd, common)) if common else gd
    return 'stuck' if cd is None else (gd, cd)


def _ref_commit(common, head):
    """Short commit of a HEAD line ("ref: refs/heads/x" or a sha), from the loose ref or packed-refs."""
    if not head: return None
    if not head.startswith('ref:'): return head[:7]
    ref = head[4:].strip()
    sha = _read(os.path.join(common, ref))
    if sha: return sha[:7]
    if s_isfile(os.path.join(common, 'packed-refs')):
        try:
            with open(resolve(os.path.join(common, 'packed-refs')), encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    if line.rstrip().endswith(' ' + ref): return line[:7]
        except OSError:
            pass
    return None


def worktrees_from_files(common):
    """The linked worktrees of a repository from <common>/worktrees/*/{gitdir,HEAD,locked}, without git (whose
    `worktree list` stats each worktree, also one on a stuck drive). [{path, branch, commit, stuck?, locked?,
    prunable?}], plus the main worktree when `common` is its .git folder."""
    out, base = [], os.path.join(common, 'worktrees')
    try: names = sorted(os.listdir(base)) if s_isdir(base) else []
    except OSError: names = []
    for n in names:
        gd = _read(os.path.join(base, n, 'gitdir'))
        if not gd: continue
        path = os.path.dirname(gd)
        head = _read(os.path.join(base, n, 'HEAD'))
        w = {'path': path, 'commit': _ref_commit(common, head)}
        if head and head.startswith('ref: refs/heads/'): w['branch'] = head[len('ref: refs/heads/'):]
        if resolve(path) is None: w['stuck'] = True
        elif not s_exists(gd): w['prunable'] = True
        if os.path.lexists(os.path.join(base, n, 'locked')): w['locked'] = True
        out.append(w)
    if os.path.basename(common) == '.git':
        main = os.path.dirname(common)
        head = _read(os.path.join(common, 'HEAD'))
        w = {'path': main, 'commit': _ref_commit(common, head)}
        if head and head.startswith('ref: refs/heads/'): w['branch'] = head[len('ref: refs/heads/'):]
        out.insert(0, w)
    return out


def dirty(repo):
    out = git(repo, 'status', '--porcelain', '--untracked-files=normal')
    if out is None: return None
    lines = [x for x in out.splitlines() if x.strip()]
    untracked = sum(1 for x in lines if x.startswith('??'))
    return {'total': len(lines), 'modified': len(lines) - untracked, 'untracked': untracked}


# ---------------------------------------------------------------- groups

def config_group():
    root = paths.ROOT
    items, secrets = [], []
    try: names = sorted(os.listdir(root))
    except OSError: names = []
    for n in names:
        p = os.path.join(root, n)
        w = walk(p) or {}
        real = resolve(p)
        kind = 'stuck' if real is None else 'dir' if os.path.isdir(real) else 'file'
        item = {'name': n, 'path': p, 'kind': kind, 'bytes': w.get('bytes', 0), 'files': w.get('files', 0),
                'partial': w.get('partial', False), 'goes': n != 'cache'}
        if real and real != os.path.abspath(p): item['link_to'] = real
        if n == 'cache': item['note'] = 'descartável: venv, binários e saída do runner são refeitos'
        if n == 'data' and real:
            h = os.path.join(real, 'handoff.md')
            if s_isfile(h):
                item['handoff_age_h'] = round((time.time() - os.path.getmtime(resolve(h))) / 3600, 1)
        items.append(item)
    if s_isdir(paths.SECRETS_DIR):                         # by name and size only: links are listed, never followed
        real = resolve(paths.SECRETS_DIR)
        for e, st in entries(real):
            secrets.append({'name': os.path.relpath(e.path, real), 'bytes': st.st_size,
                            **({'link': True} if stat.S_ISLNK(st.st_mode) else {})})
    from watch_core import config as wc
    return {'root': root, 'legacy': not wc.is_agent_layout(root), 'items': items, 'secrets': secrets,
            'bytes': sum(i['bytes'] for i in items if i['goes'])}


def secret_like(key):
    """True for a config key whose value may be a secret: anything under "vpn" or a leaf that looks like a credential
    (CRED_KEY). Such a value is shown only when it is a path that exists here."""
    return key == 'vpn' or key.startswith(('vpn.', 'vpn[')) or bool(CRED_KEY.search(key.rsplit('.', 1)[-1]))


def cited_paths(raw, skip_dirs, repo_roots=()):
    """Paths the config cites outside the instance folder and the workspace. A repository itself (repo_roots) is in
    the desktop group; a file inside one stays here (usually ignored by git, so a new clone never brings it)."""
    out, seen = [], set()
    for key, val in strings(raw):
        if key in DESKTOP_KEYS or re.fullmatch(r'repos\[\d+\]\.(path|worktrees)', key) or key.startswith('_'): continue
        p = expand(val)
        if not p or p in seen: continue
        stuck = resolve(p) is None
        if re.search(r'\s', p) and (stuck or not s_exists(p)): continue   # a command, not a path
        if inside(p, paths.ROOT) or any(inside(p, d) for d in skip_dirs if d) or (resolve(p) or p) in repo_roots: continue
        seen.add(p)
        leaf = key.rsplit('.', 1)[-1]
        cred = bool(CRED_KEY.search(leaf) or CRED_KEY.search(os.path.basename(p)))
        exists = None if stuck else s_exists(p)
        if exists is False and secret_like(key):         # a base64 key or a password that starts with "/": never shown
            out.append({'key': key, 'credential': cred, 'exists': False, 'hidden': True}); continue
        e = {'key': key, 'path': p, 'exists': exists, 'credential': cred,
             'kind': None if stuck else ('dir' if s_isdir(p) else 'file')}
        if stuck: e['stuck'] = True
        if e['exists']:
            w = walk(p) or {}
            e.update(bytes=w.get('bytes'), files=w.get('files'), partial=w.get('partial', False))
        out.append(e)
    return out


def machine_credentials(raw, texts):
    types = source_types(raw)
    blob = '\n'.join(t for _, t in texts)
    tools = [t for t in raw.get('tools') or [] if isinstance(t, dict)]
    repos = [r for r in raw.get('repos') or [] if isinstance(r, dict)]
    uses = {
        'git': bool(repos) or bool(types & GIT_CRED_SOURCES) or 'git-credentials' in blob,
        'gh': bool(types & GH_SOURCES) or any(t.get('name') == 'gh' for t in tools) or bool(repos),
        'az': bool(types & AZ_SOURCES) or bool(re.search(r'''['"]az['"]|\baz (account|login|rest)\b''', blob)),
        'aws': 'k8s' in types or bool(re.search(r'''['"]aws['"]|\baws (sso|eks|sts)\b''', blob)),
        'kube': 'k8s' in types or 'kubectl' in blob,
    }
    cand = [
        ('git', '~/.git-credentials', 'credencial do git por https (ADO, GitLab, GitHub)'),
        ('gh', '~/.config/gh', 'login do gh (conta padrão)'),
        ('az', '~/.azure', 'cache do az (Teams, Outlook, ADO Pipelines)'),
        ('aws', '~/.aws', 'perfis e cache do AWS SSO'),
        ('kube', '~/.kube', 'kubeconfig dos clusters'),
    ]
    out = []
    for what, p, why in cand:
        full = os.path.expanduser(p)
        if not uses[what] or not s_exists(full): continue
        w = walk(full) or {}
        out.append({'what': what, 'path': full, 'why': why, 'bytes': w.get('bytes'), 'files': w.get('files')})
    inbox = os.path.expanduser(os.environ.get('WORK_INBOX_HOME') or '~/.config/work-inbox')
    for perfil in sorted({e.get('perfil') for e in raw.get('sources') or []
                          if isinstance(e, dict) and isinstance(e.get('perfil'), str) and e.get('perfil')}):
        p = os.path.join(inbox, 'profiles', perfil)
        w = walk(p) or {}
        out.append({'what': 'work-inbox', 'path': p, 'why': f'perfil {perfil} do work-inbox (conta, tenant, credencial do Slack)',
                    'bytes': w.get('bytes'), 'files': w.get('files'), 'exists': s_isdir(p)})
    return out, uses


def login_again(raw, uses):
    types = source_types(raw)
    behaviors = {b for b in raw.get('behaviors') or [] if isinstance(b, str)}
    out = [{'what': 'Claude Code', 'how': 'claude (login no navegador)',
            'why': 'recomendado entrar de novo, para os dois computadores não dividirem o mesmo refresh token'}]
    if uses.get('az'):
        out.append({'what': 'az', 'how': 'az login --tenant <tenant> --use-device-code',
                    'why': 'o cache do az pode não valer no outro computador'})
    if uses.get('aws'):
        out.append({'what': 'AWS SSO', 'how': 'aws sso login --sso-session <sessão> --no-browser',
                    'why': 'a sessão do SSO dura horas'})
    if 'slack' in types:
        out.append({'what': 'Slack', 'how': 'cookie novo pelo navegador no perfil do work-inbox',
                    'why': 'sessão do navegador (xoxc e xoxd): vale até vencer, sem renovação'})
    if types & {'teams', 'teams_presenca'}:
        out.append({'what': 'Teams web', 'how': 'copiar só com o runner antigo parado; senão, login de novo',
                    'why': 'o refresh token é trocado a cada uso: dois computadores derrubam um ao outro'})
    if 'whatsapp' in types:
        out.append({'what': 'WhatsApp', 'how': 'a sessão vai copiada; nunca as duas pontes rodando',
                    'why': 'aparelho conectado: duas pontes com a mesma sessão derrubam o aparelho'})
    if behaviors & {'job-search', 'job-scout'}:
        out.append({'what': 'LinkedIn', 'how': 'cookie novo pelo navegador se pedir verificação',
                    'why': 'cookie de sessão; num IP novo o site pode pedir verificação'})
    return out


def credentials_group(raw, skip_dirs, texts, repo_roots=()):
    cited = cited_paths(raw, skip_dirs, repo_roots)
    machine, uses = machine_credentials(raw, texts)
    return {'cited': cited, 'machine': machine, 'login_again': login_again(raw, uses)}


def memory_sharers(cwd):
    """Other instances whose session opens in the same cwd (they read the same Claude Code memory)."""
    out, base = [], paths.wc.agent_base()
    try: names = sorted(os.listdir(base))       # not paths.instances(): it stats each config without resolve(), and an
    except OSError: names = []                  # instance whose config/ is a link into a stuck drive would hang it
    for n in names:
        if n == paths.NAME or not paths.valid_name(n): continue
        for f in (os.path.join(base, n, 'config', 'config.json'), os.path.join(base, n, 'config.json')):
            if not s_isfile(f): continue
            try:
                with open(resolve(f), encoding='utf-8') as fh: other = json.load(fh)
            except (OSError, ValueError): continue
            if isinstance(other, dict) and session_cwd(other) == cwd: out.append(n)
            break
    return out


def repo_info(p, role):
    if resolve(p) is None: return {'path': p, 'role': role, 'exists': None, 'stuck': True}
    e = {'path': p, 'role': role, 'exists': s_isdir(p)}
    if not e['exists']: return e
    dirs = git_dirs(p)
    if dirs == 'stuck':                                  # the repository's own git folder is on a stuck drive
        e.update(git=True, stuck=True); return e
    top = git(p, 'rev-parse', '--show-toplevel')
    if top is None:
        w = walk(p) or {}
        e.update(git=False, bytes=w.get('bytes'), files=w.get('files'), partial=w.get('partial', False)); return e
    remotes, urls = {}, {}
    for line in (git(p, 'config', '--get-regexp', r'^remote\..*\.url$') or '').splitlines():
        k, _, url = line.partition(' ')
        remotes[k[len('remote.'):-len('.url')]] = mask_url(url.strip())
        urls[k[len('remote.'):-len('.url')]] = clean_url(url)          # what the export clones from (PLN1214)
    full = (git(p, 'rev-parse', 'HEAD') or '').strip() or None
    e.update(git=True, top=top.strip(), remotes=remotes, urls=urls,
             branch=(git(p, 'rev-parse', '--abbrev-ref', 'HEAD') or '').strip() or None,
             commit=full[:7] if full else None, commit_full=full, dirty=dirty(p))
    listed = worktrees_from_files(dirs[1]) if isinstance(dirs, tuple) else []
    if any(w.get('stuck') for w in listed):              # git would stat the stuck one: the list from the files
        found = listed
    else:
        found, cur = [], {}
        for line in (git(p, 'worktree', 'list', '--porcelain') or '').splitlines() + ['']:
            if not line.strip():
                if cur.get('path'): found.append(cur)
                cur = {}; continue
            k, _, v = line.partition(' ')
            if k == 'worktree': cur['path'] = v
            elif k == 'branch': cur['branch'] = v.replace('refs/heads/', '', 1)
            elif k == 'HEAD': cur['commit'], cur['commit_full'] = v[:7], v
            elif k in ('prunable', 'locked'): cur[k] = True
    wts = []
    for cur in found:
        if resolve(cur['path']) == resolve(e['top']): continue
        if resolve(cur['path']) is None: cur['stuck'] = True
        cur['dirty'] = dirty(cur['path']) if not cur.get('stuck') and s_isdir(cur['path']) else None
        wts.append(cur)
    e['worktrees'] = wts
    return e


def desktop_group(raw, workspace):
    ws = None
    if workspace:
        info = link_info(workspace)
        w = walk(workspace, media=True)
        ws = {**info, 'exists': None if info['stuck'] else w is not None,
              'context': s_isfile(os.path.join(workspace, 'CONTEXT.md'))}
        if w: ws.update(w)
    cwd = session_cwd(raw)
    cc = os.path.expanduser(os.environ.get('CLAUDE_CONFIG_DIR') or '~/.claude')
    proj = os.path.join(cc, 'projects', slug(cwd))
    mem_p = os.path.join(proj, 'memory')
    mi = link_info(mem_p)
    mem = {**mi, 'exists': None if mi['stuck'] else s_exists(mem_p), 'project': proj, 'cwd': cwd,
           'in_workspace': bool(workspace) and inside(mem_p, workspace), 'shared_with': memory_sharers(cwd)}
    if mem['exists']:
        w = walk(mem_p) or {}
        mem.update(bytes=w.get('bytes'), files=w.get('files'))
    tr = {'files': 0, 'bytes': 0, 'last_bytes': 0}
    if s_isdir(proj):                      # memory/ (often a link into the workspace) is never entered nor stat'ed
        last, real = 0, resolve(proj)
        for e, st in entries(real, prune=('memory',)):
            if not stat.S_ISREG(st.st_mode) or not fnmatch.fnmatch(e.name, '*.jsonl'): continue
            tr['files'] += 1; tr['bytes'] += st.st_size
            if os.path.dirname(e.path) == real and st.st_mtime > last: last, tr['last_bytes'] = st.st_mtime, st.st_size
    repos, seen = [], set()
    cand = [(cwd, 'session.cwd')] + [(os.path.expanduser(r['path']).rstrip('/') or '/', f'repos: {r.get("name") or os.path.basename(r["path"].rstrip("/"))}')
                                     for r in raw.get('repos') or [] if isinstance(r, dict) and isinstance(r.get('path'), str)]
    for p, role in cand:
        real = resolve(p) or p
        if real in seen: continue
        if role == 'session.cwd' and real == resolve(home()) and not s_isdir(os.path.join(p, '.git')):
            continue                     # the session opens in ~: the HOME is not a repository
        seen.add(real)
        repos.append(repo_info(p, role))
    return {'workspace': ws, 'memory': mem, 'transcripts': tr, 'repos': repos}


def vpn_group(raw, workspace):
    mentions, unread = [], []
    files = [paths.INSTRUCTIONS] + ([os.path.join(workspace, 'CONTEXT.md')] if workspace else [])
    for f in files:
        if resolve(f) is None: unread.append(f); continue
        if not s_isfile(f): continue
        try:
            with open(resolve(f), encoding='utf-8', errors='replace') as fh: lines = fh.read().splitlines()
        except OSError: continue
        for i, line in enumerate(lines, 1):     # only the words that matched: the line may hold a host or a password
            words = sorted({m.group(0) for m in VPN_WORDS.finditer(line)}, key=str.lower)
            if words: mentions.append({'file': f, 'line': i, 'words': words})
    block = raw.get('vpn')
    keys = sorted(block) if isinstance(block, dict) else None      # the keys only: a value may be a key or a password
    return {'has_block': 'vpn' in raw, 'keys': keys, 'mentions': mentions, 'unread': unread}


def pinned_kind(p):
    h = home()
    if p == h or p.startswith(h + '/'): return 'home'
    if re.match(r'/mnt/[a-z]/Users/[^/]+', p): return 'windows_user'
    if re.match(r'/mnt/[a-z](/|$)', p): return 'windows'
    return None


def pinned_group(raw, texts):
    h = re.escape(home())
    rx = re.compile(r'(?:' + h + r'(?=[/\s\'"`]|$)|/mnt/[a-z](?=/))[^\s\'"`),;\]}>]*')
    out, seen = [], set()
    for key, val in strings(raw):
        if key.startswith('_'): continue
        if secret_like(key) and not s_exists(expand(val) or ''): continue    # the value may be a secret (cited_paths)
        for m in rx.finditer(val):
            p = m.group(0).rstrip('.:')
            if (key, p) in seen or not pinned_kind(p): continue
            seen.add((key, p)); out.append({'where': f'config.json: {key}', 'path': p, 'kind': pinned_kind(p)})
    for f, text in texts:
        if resolve(f) == resolve(paths.CONFIG): continue
        for i, line in enumerate(text.splitlines(), 1):
            for m in rx.finditer(line):
                p = m.group(0).rstrip('.:')
                if (f, p) in seen or not pinned_kind(p): continue
                seen.add((f, p)); out.append({'where': f'{f}:{i}', 'path': p, 'kind': pinned_kind(p)})
    return out


# ---------------------------------------------------------------- inventory

def inventory(raw, errors=()):
    probe_drives()
    _END[0] = time.monotonic() + TOTAL_S
    try: workspace = paths.workspace_for(raw, paths.NAME)
    except ValueError: workspace = None
    texts = list(local_texts())
    skip = [workspace]          # what sits in the workspace goes with it; a credential inside a repository does not
                                # (it is usually ignored by git, so a new clone never brings it): it stays listed
    roots = {resolve(os.path.expanduser(r['path'])) or r['path'] for r in raw.get('repos') or []
             if isinstance(r, dict) and isinstance(r.get('path'), str)} | {resolve(session_cwd(raw)) or session_cwd(raw)}
    inv = {'instance': paths.NAME, 'home': home(), 'config_errors': list(errors), 'stuck_drives': sorted(STUCK),
           'config': config_group(),
           'credentials': credentials_group(raw, skip, texts, roots),
           'desktop': desktop_group(raw, workspace),
           'vpn': vpn_group(raw, workspace),
           'pinned': pinned_group(raw, texts)}
    import export_deps                       # here, not at the top: export_deps imports this module
    inv['dependencies'] = export_deps.group(raw, workspace, texts)
    d, c = inv['desktop'], inv['credentials']
    total = inv['config']['bytes']
    # only the credentials go in the package (export_pack): the other cited paths are listed, never counted
    total += sum(e.get('bytes') or 0 for e in c['cited'] if e['credential'] and e.get('exists'))   # hidden ones never exist
    total += sum(e.get('bytes') or 0 for e in c['machine'])
    if d['workspace']: total += d['workspace'].get('bytes') or 0
    if d['memory'].get('exists') and not d['memory']['in_workspace']: total += d['memory'].get('bytes') or 0
    inv['package_bytes'] = total
    return inv


KIND_TEXT = {'home': 'HOME desta máquina: o restore troca o prefixo',
             'windows_user': 'usuário do Windows: o restore troca o usuário',
             'windows': 'disco do Windows: precisa existir no destino'}


def _size(e, files=True):
    if not e or e.get('bytes') is None: return 'tamanho ?'
    s = human(e['bytes'])
    if files and e.get('files') is not None: s += f', {e["files"]} arq.'
    if e.get('stuck'): s += ', disco não respondeu'
    elif e.get('partial'): s += ', parcial (passou do tempo)'
    return s


def _dirty(d):
    if d is None: return 'mudanças: ?'
    if not d['total']: return 'sem mudança sem commit'
    return f'{d["total"]} mudança(s) sem commit ({d["modified"]} modificado(s), {d["untracked"]} não rastreado(s))'


def render(inv):
    L = [f'== EXPORT (dry) {inv["instance"]}: inventário para levar a outro computador; nada foi gravado', '']
    for e in inv['config_errors']: L.append(f'aviso: config com erro: {e}')
    if inv.get('stuck_drives'):
        L.append(f'aviso: disco sem resposta ({", ".join(inv["stuck_drives"])}): o que está nele ficou de fora; rode de novo quando ele voltar')
    c = inv['config']
    L.append(f'-- Config e estado: {show(c["root"])}' + (' (pasta antiga, fora de ~/.config/agent)' if c['legacy'] else ''))
    for i in c['items']:
        tag = 'vai' if i['goes'] else 'não vai'
        extra = f' ({i["note"]})' if i.get('note') else ''
        if 'handoff_age_h' in i: extra += f' (handoff.md de {str(i["handoff_age_h"]).replace(".", ",")} h atrás)'
        elif i['name'] == 'data' and i['kind'] != 'stuck': extra += ' (sem handoff.md)'
        lk = f' -> link para {show(i["link_to"])}' if i.get('link_to') else ''
        size = 'disco não respondeu' if i['kind'] == 'stuck' else _size(i)
        L.append(f'  {tag:8s} {i["name"]}{"/" if i["kind"] == "dir" else ""}{lk}  {size}{extra}')
    if c['secrets']:
        L.append('  secrets (só nome e tamanho):')
        for s in c['secrets']: L.append(f'           {s["name"]}  {human(s["bytes"])}' + (' (link, não seguido)' if s.get('link') else ''))
    L.append('')
    cr = inv['credentials']
    L.append('-- Credenciais')
    creds = [e for e in cr['cited'] if e['credential']]
    others = [e for e in cr['cited'] if not e['credential']]
    if creds:
        L.append('  citadas no config, fora da pasta da instância:')
        for e in creds:
            if e.get('hidden'): L.append(f'    {e["key"]}: valor não mostrado (não é um caminho que exista aqui)'); continue
            st = 'disco não respondeu' if e.get('stuck') else _size(e) if e['exists'] else 'NÃO EXISTE aqui'
            L.append(f'    {e["key"]}: {show(e["path"])}  {st}')
    else:
        L.append('  nenhuma credencial fora da pasta citada no config')
    for e in cr['machine']:
        st = _size(e) if e.get('exists', True) else 'NÃO EXISTE aqui'
        L.append(f'  {e["what"]}: {show(e["path"])}  {st}  ({e["why"]})')
    if others:
        L.append('  outros caminhos citados no config (não vão no export nem entram na estimativa; decidir se vão à parte):')
        for e in others:
            if e.get('hidden'): L.append(f'    {e["key"]}: valor não mostrado (não é um caminho que exista aqui)'); continue
            st = 'disco não respondeu' if e.get('stuck') else _size(e) if e['exists'] else 'não existe aqui'
            L.append(f'    {e["key"]}: {show(e["path"])}  {st}')
    L.append('  precisa login de novo no outro computador:')
    for e in cr['login_again']: L.append(f'    {e["what"]}: {e["how"]} ({e["why"]})')
    L.append('')
    d = inv['desktop']
    L.append('-- Desktop do agente')
    ws = d['workspace']
    if not ws: L.append('  workspace: nenhum (desligado no config)')
    elif ws['stuck']: L.append(f'  workspace: {show(ws["path"])} (disco não respondeu)')
    elif not ws['exists']: L.append(f'  workspace: {show(ws["path"])} (não existe)')
    else:
        lk = f' -> link para {show(ws["link_to"])}' if ws['link_to'] else ''
        L.append(f'  workspace: {show(ws["path"])}{lk}  {_size(ws)}' + ('' if ws['context'] else ', sem CONTEXT.md'))
        if ws.get('media_files'):
            L.append(f'    mídia acima de 20 MB: {ws["media_files"]} arq., {human(ws["media_bytes"])} (não vai, só contada)')
    m = d['memory']
    if m['stuck']: L.append(f'  memória do Claude Code: {show(m["path"])} (disco não respondeu)')
    elif m['exists']:
        lk = f' -> link para {show(m["link_to"])}' if m['link_to'] else ''
        where = ' (vai com o workspace)' if m['in_workspace'] else ''
        L.append(f'  memória do Claude Code: {show(m["path"])}{lk}  {_size(m)}{where}')
    else:
        L.append(f'  memória do Claude Code: nenhuma em {show(m["path"])}')
    if m['shared_with']:
        L.append(f'    dividida com {", ".join(m["shared_with"])} (mesma pasta de sessão {show(m["cwd"])}): vai inteira, a outra instância também lê')
    t = d['transcripts']
    L.append(f'  transcripts .jsonl: {t["files"]} arq., {human(t["bytes"])} (não vai; o último tem {human(t["last_bytes"])})')
    if not d['repos']: L.append('  repositórios: nenhum (session.cwd é o HOME e não há repos)')
    for r in d['repos']:
        if r.get('stuck'): L.append(f'  {r["role"]}: {show(r["path"])} (disco não respondeu)'); continue
        if not r['exists']: L.append(f'  {r["role"]}: {show(r["path"])} (não existe aqui)'); continue
        if not r.get('git'):
            L.append(f'  {r["role"]}: {show(r["path"])} (sem git: {_size(r)})'); continue
        rem = ', '.join(f'{k} {v}' for k, v in sorted(r['remotes'].items())) or 'sem remote'
        L.append(f'  {r["role"]}: {show(r["path"])}  {rem}; branch {r["branch"]} em {r["commit"]}; {_dirty(r["dirty"])}')
        clean = [w for w in r['worktrees'] if w.get('dirty') and not w['dirty']['total']]
        for w in r['worktrees']:
            if w in clean: continue
            L.append(f'    worktree {show(w["path"])}: branch {w.get("branch") or "(solta)"} em {w.get("commit")}; '
                     + (_dirty(w.get('dirty')) if w.get('dirty') is not None
                        else 'disco não respondeu' if w.get('stuck') else 'pasta não existe')
                     + ('; prunable' if w.get('prunable') else ''))
        if clean:
            L.append(f'    mais {len(clean)} worktree(s) sem mudança sem commit (lista completa no --json)')
    L.append('')
    v = inv['vpn']
    L.append('-- VPN')
    if not v['has_block']: L.append('  sem bloco vpn no config')
    elif v['keys'] is None: L.append('  bloco vpn no config (não é um objeto)')
    else: L.append('  bloco vpn no config, chaves: ' + (', '.join(v['keys']) or 'nenhuma') + ' (valores não mostrados)')
    for x in v['mentions']: L.append(f'  {show(x["file"])}:{x["line"]}: cita {", ".join(x["words"])}')
    for f in v.get('unread') or []: L.append(f'  {show(f)}: não lido (disco não respondeu)')
    if not v['mentions'] and not v.get('unread'): L.append('  nenhuma VPN citada em instructions.md nem no CONTEXT.md')
    L.append('')
    L.append('-- Caminhos presos a esta máquina')
    if not inv['pinned']: L.append('  nenhum')
    for p in inv['pinned']: L.append(f'  {show(p["where"])}: {p["path"]} ({KIND_TEXT[p["kind"]]})')
    L.append('')
    import export_deps
    L += export_deps.render(inv['dependencies'])
    L.append('')
    L.append(f'Pacote estimado (sem cache, mídia, transcripts e repositórios, que são clonados de novo): {human(inv["package_bytes"])}')
    return L


def cli(rest):
    """agent.py <instance> --export --dry [--json]; without --dry, the real export (export_pack.py, PLN1214)."""
    if '--dry' not in rest:
        import export_pack
        return export_pack.cli(rest)
    extra = [a for a in rest if a not in ('--export', '--dry', '--json')]
    if extra: sys.exit(f'uso: agent.py {paths.NAME} --export --dry [--json] (argumento desconhecido: {" ".join(extra)})')
    if '--dry' not in rest:
        print(f'agent.py {paths.NAME} --export: por enquanto só existe --export --dry (o inventário); '
              'gravar o pacote vem na próxima entrega', file=sys.stderr)
        return 2
    if not os.path.isfile(paths.CONFIG or ''):
        insts = paths.instances()
        sys.exit(f'instancia {paths.NAME} nao existe (sem config em {paths.ROOT}); instancias: '
                 + (', '.join(insts) if insts else 'nenhuma'))
    errors = []
    try:
        with open(paths.CONFIG, encoding='utf-8') as f: raw = json.load(f)
        if not isinstance(raw, dict): raise ValueError('config.json precisa ser um objeto JSON')
    except (OSError, ValueError) as e:
        raw, errors = {}, [f'{os.path.basename(paths.CONFIG)} ilegivel: {e}']
    if not errors:
        try:
            import schema, adapters
            errors = schema.validate(schema.normalize(raw), paths.behavior_file, adapters.existe)[0]
        except Exception as e:                  # the inventory never depends on a valid config
            errors = [f'{type(e).__name__}: {e}']
    inv = inventory(raw, errors)
    if '--json' in rest: print(json.dumps(inv, ensure_ascii=False, indent=1))
    else: print('\n'.join(render(inv)))
    return 0

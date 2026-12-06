#!/usr/bin/env python3
"""System packages and environments an instance needs on another computer (PLN1234). Two halves:

  group(raw, workspace, texts)   the "dependencies" group of the export inventory (export_inventory.inventory): the
      commands the config, the instance's texts (instructions.md, CONTEXT.md, local adapters and behaviors), the
      enabled behaviors and the adapters of the config's sources and hooks cite, each with its path here, where it comes
      from (apt, npm global, ~/.dotnet, ~/.local/bin, a venv...), its version and where it was cited; the Python venvs
      cited (Python version and the installed packages, from the *.dist-info names); the .NET SDKs beside the dotnet
      found; the Playwright browsers; the instance folders with a package.json.
  bootstrap(deps, ...)           at the restore: the text of data/bootstrap.sh and its requirements files. The script
      only checks (command -v, a folder, the venv's bin/python and pyvenv.cfg, none of them run) and prints what is missing with the command to install it.
      With --install it makes the venvs again and runs npm in the instance's own package.json folders, nothing else: a
      system package (apt, sudo), a download piped to a shell (dotnet-install, az) and a global npm package are only
      printed, for the person to run.

Read only, like the rest of the inventory, and never a secret:
  - only names from CATALOG are looked for in texts, and what is kept is the name and file:line, never the line;
  - a config value under a credential-looking key (inv.secret_like) is never read, and from a value of the "vpn"
    block only the VPN clients of the catalog are kept (openconnect, openvpn, wg), with the key; from a command
    option only the program is kept (first word that is not VAR=value), and only when it is an executable found here;
  - a version comes from dpkg-query, folder names or pyvenv.cfg; a program is run with --version only when it is in
    VERSION_ARGS (a fixed list of programs that write nothing: never az, dotnet, gpg or npm, and never a name that
    came from the config), with a short timeout and no stdin;
  - PATH folders on a drive that did not answer are skipped (inv.resolve), so `which` never hangs on /mnt/<drive>.
"""
import os, re, shlex, subprocess

import paths
import export_inventory as inv

NAME_RX = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,40}')
PKG_RX = re.compile(r'(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9.+_-]{0,80}')
REQ_RX = re.compile(r'([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9._!-]*)(\+[A-Za-z0-9.]+)?')
VER_RX = re.compile(r'\d+(?:\.\d+)+[\w.+~-]*')
SDK_RX = re.compile(r'\d+\.\d+\.\d+[\w.-]*')
# folder of ~/.cache/ms-playwright (before -<revision>) -> what `npx playwright install` takes; they are not the same word
BROWSERS = {'chromium': 'chromium', 'chromium_headless_shell': 'chromium-headless-shell', 'firefox': 'firefox',
            'webkit': 'webkit'}
MAX_CITED = 3
MAX_PACKAGES = 3000


def _c(apt=None, cmd=None, amb=False):
    return {'apt': apt, 'cmd': cmd, 'amb': amb}


# name -> how to install it on a Debian/Ubuntu WSL. amb: a short or common word, matched in texts only where a command
# is written (after a quote, a backtick, a pipe, sudo, or at the start of a line and followed by an argument).
CATALOG = {
    'openconnect': _c('openconnect'), 'openvpn': _c('openvpn'), 'wg': _c('wireguard-tools', amb=True),
    'vpnc-script': _c('vpnc-scripts'),
    'chromium': _c('chromium'), 'chromium-browser': _c('chromium-browser'),
    'google-chrome': _c(cmd='instale o Google Chrome pelo pacote .deb do fabricante'),
    'playwright': _c(cmd='npx playwright install chromium'),
    'sqlcmd': _c(cmd='sudo ACCEPT_EULA=Y apt-get install -y mssql-tools18 unixodbc-dev  '
                     '# com o repositório de pacotes da Microsoft configurado'),
    'az': _c(cmd='curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash', amb=True),
    'gh': _c('gh', amb=True), 'git': _c('git', amb=True), 'jq': _c('jq', amb=True), 'curl': _c('curl', amb=True),
    'node': _c('nodejs', amb=True), 'npm': _c('npm', amb=True), 'npx': _c('npm', amb=True),
    'python3': _c('python3 python3-venv', amb=True), 'pipx': _c('pipx'),
    'dotnet': _c(cmd='curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel LTS --install-dir ~/.dotnet',
                 amb=True),
    'kubectl': _c(cmd='sudo snap install kubectl --classic'),
    'aws': _c(cmd='instale o AWS CLI v2 (docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)',
              amb=True),
    'docker': _c(cmd='Docker Desktop com a integração do WSL ligada, ou: sudo apt-get install -y docker.io', amb=True),
    'ffmpeg': _c('ffmpeg'), 'whisperx': _c(cmd='pip install whisperx  # dentro do venv que o usa'),
    'nvidia-smi': _c(cmd='driver da NVIDIA (no WSL ele vem do driver do Windows)'),
    'gpg': _c('gnupg', amb=True), 'tmux': _c('tmux', amb=True), 'psql': _c('postgresql-client', amb=True),
    'sqlite3': _c('sqlite3'), 'rclone': _c('rclone'), 'pandoc': _c('pandoc'), 'pdftotext': _c('poppler-utils'),
    'tesseract': _c('tesseract-ocr'), 'soffice': _c('libreoffice'), 'unzip': _c('unzip', amb=True),
    'claude': _c(cmd='npm install -g @anthropic-ai/claude-code', amb=True),
}
# programs that print their version and write nothing; run only when there is no dpkg version
VERSION_ARGS = {'node': ['--version'], 'python3': ['--version'], 'git': ['--version'], 'gh': ['--version'],
                'openconnect': ['--version'], 'openvpn': ['--version'], 'ffmpeg': ['-version'], 'jq': ['--version'],
                'tmux': ['-V'], 'psql': ['--version'], 'docker': ['--version'], 'sqlcmd': ['--version'],
                'rclone': ['--version'], 'pandoc': ['--version']}
VERSION_S = 3
# shell words and base programs every system has: never listed
BASE = set('''echo cd test true false cat ls cp mv rm mkdir rmdir sleep date grep egrep sed awk head tail sort uniq cut tr wc
tee xargs find bash sh dash env kill pkill pgrep ps printf touch chmod chown ln tar gzip gunzip which command export set
source exit timeout nohup nice time exec sudo flock read for while do done if then else fi until case esac eval wait
trap local return basename dirname realpath readlink mktemp stat du df id whoami hostname uname seq yes diff cmp
python'''.split())
# programs that run another one: the next words are looked at too
WRAPPERS = {'sudo', 'env', 'nohup', 'nice', 'exec', 'time', 'flock', 'timeout', 'bash', 'sh', 'python3', 'python',
            'node', 'npx', 'xargs', 'systemd-run', 'unshare'}
COMMAND_KEY = re.compile(r'(^|_)(cmd|command|comando|script|lock|setup|exec|run)$|^env_(up|down|url)$|^tests?$', re.I)
ORIGIN_TEXT = {'apt': 'apt', 'npm-global': 'npm global', 'nvm': 'nvm', 'dotnet-install': '~/.dotnet',
               'local-bin': '~/.local/bin', 'venv': 'venv', 'pipx': 'pipx', 'snap': 'snap', 'windows': 'Windows',
               'usr-local': '/usr/local', 'home': 'pasta do usuário', 'system': 'sistema', 'other': 'outro lugar'}

_PLAIN = sorted((n for n, c in CATALOG.items() if not c['amb']), key=len, reverse=True)
_AMB = sorted((n for n, c in CATALOG.items() if c['amb']), key=len, reverse=True)
PLAIN_RX = re.compile(r'(?<![\w./-])(' + '|'.join(map(re.escape, _PLAIN)) + r')(?![\w-])')
AMB_RX = re.compile(r'''(?:^\s*(?:[$>]\s+)?|[`'"(|;&]\s*|\bsudo\s+)(''' + '|'.join(map(re.escape, _AMB))
                    + r''')(?=['"`]|\s+[\w./~'"-])''')
# the VPN clients of the catalog, as the config's vpn block may name them (the product, not always the program)
VPN_CLIENTS = {'wireguard': 'wg', 'wg-quick': 'wg'}
VPN_RX = re.compile(r'(?<![\w./-])(openconnect|openvpn|vpnc-script|wg-quick|wireguard|wg)(?![\w-])', re.I)
PATH_RX = re.compile(r'(?:~|/)[\w.+@-]*(?:/[\w.+@-]+)+')


# ---------------------------------------------------------------- this machine (read only)

_INDEX = [None]


def path_index():
    """{program name: first path in PATH}. One listing per PATH folder; a folder on a stuck drive is never touched."""
    if _INDEX[0] is None:
        idx = {}
        for d in (os.environ.get('PATH') or '').split(os.pathsep):
            if not d.startswith('/'): continue
            real = inv.resolve(d)
            if real is None: continue
            try: names = os.listdir(real)
            except OSError: continue
            for n in names: idx.setdefault(n, os.path.join(d, n))
        _INDEX[0] = idx
    return _INDEX[0]


def which(name):
    p = path_index().get(name)
    return p if p and executable(p) else None


def executable(p):
    return bool(inv.s_isfile(p) and os.access(inv.resolve(p), os.X_OK))


def _under(p, base):
    return p == base or p.startswith(base + '/')


def venv_root(p):
    """The venv a path belongs to (itself or up to 3 folders above): the one with pyvenv.cfg. None when there is none."""
    cur = p.rstrip('/')
    for _ in range(4):
        if not cur or cur == '/': break
        if inv.s_isfile(os.path.join(cur, 'pyvenv.cfg')): return cur
        cur = os.path.dirname(cur)
    return None


def npm_package(real):
    m = re.search(r'/node_modules/((?:@[^/]+/)?[^/]+)/', real)
    return m.group(1) if m and PKG_RX.fullmatch(m.group(1)) else None


def origin(p):
    """(where the program comes from, its npm package when it is a global one)."""
    real, h = inv.resolve(p) or p, inv.home()
    if _under(p, h + '/.dotnet') or _under(real, h + '/.dotnet'): return 'dotnet-install', None
    if re.match(r'/mnt/[a-z]/', real): return 'windows', None
    pkg = npm_package(real)
    if pkg and pkg not in ('npm', 'corepack'): return 'npm-global', pkg
    if _under(real, h + '/.nvm'): return 'nvm', None
    if '/pipx/venvs/' in real: return 'pipx', None
    if venv_root(os.path.dirname(p)): return 'venv', None
    if _under(p, h + '/.local/bin'): return 'local-bin', None
    if real.startswith('/snap/') or real == '/usr/bin/snap': return 'snap', None
    if real.startswith('/usr/local/'): return 'usr-local', None
    if real.startswith(('/usr/', '/bin/', '/sbin/', '/opt/', '/lib/')): return 'apt', None
    if _under(real, h): return 'home', None
    return 'other', None


def _out(*cmd):
    try:
        r = subprocess.run(list(cmd), capture_output=True, text=True, timeout=VERSION_S, stdin=subprocess.DEVNULL, cwd='/')
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError, ValueError):
        return 1, ''


def dpkg(p):
    """(package, version) that owns a program, from dpkg-query (read only); (None, None) when dpkg does not know it."""
    q = which('dpkg-query')
    if not q: return None, None
    for cand in dict.fromkeys((inv.resolve(p) or p, p)):
        rc, out = _out(q, '-S', cand)
        m = re.match(r'([a-z0-9][a-z0-9.+-]+)(?::\w+)?: ', out) if rc == 0 else None
        if not m: continue
        rc, ver = _out(q, '-W', '-f', '${Version}', m.group(1))
        return m.group(1), (ver.strip()[:60] or None) if rc == 0 else None
    return None, None


def version(name, p):
    args = VERSION_ARGS.get(name)
    if not args: return None
    rc, out = _out(p, *args)
    m = VER_RX.search(out.splitlines()[0]) if rc == 0 and out.strip() else None
    return m.group(0)[:60] if m else None


# ---------------------------------------------------------------- what is cited

class Found:
    def __init__(self):
        self.cmds, self.paths = {}, {}          # name -> {'path': forced path or None, 'cited': [where]}; path -> [where]

    def add(self, name, where, path=None):
        e = self.cmds.setdefault(name, {'path': path, 'cited': []})
        if where not in e['cited'] and len(e['cited']) < MAX_CITED: e['cited'].append(where)

    def add_path(self, p, where):
        w = self.paths.setdefault(p, [])
        if where not in w and len(w) < MAX_CITED: w.append(where)

    def text(self, text, where_of):
        """Catalog names and path-looking words of a text; where_of(line number) says where."""
        for i, line in enumerate(text.splitlines(), 1):
            if len(line) > 4000: continue
            for rx in (PLAIN_RX, AMB_RX):
                for m in rx.finditer(line): self.add(m.group(1), where_of(i))
            if '/' in line:
                for m in PATH_RX.finditer(line):
                    p = inv.expand(m.group(0).rstrip('.'))
                    if p: self.add_path(p, where_of(i))

    def names(self, text, where):
        """A value of the config's vpn block (it may be a key or a password): only the catalog names in it, as whole
        words; never a path, never another word of it."""
        for m in VPN_RX.finditer(text[:4000]): self.add(VPN_CLIENTS.get(m.group(1).lower(), m.group(1).lower()), where)

    def command(self, cmd, where):
        """A config value that is a command: per segment, the first word that is not VAR=value nor an option, looking
        past wrappers (sudo, flock, timeout...); kept when it is in the catalog or is an executable found here."""
        for seg in re.split(r'&&|\|\||[|;\n]|\$\(|`', cmd):
            try: words = shlex.split(seg)
            except ValueError: words = seg.split()
            skips = 0                           # words that may be skipped: the arguments of a wrapper (flock <file>)
            for w in words[:10]:
                if re.fullmatch(r'[A-Za-z_]\w*=.*', w) or w.startswith('-'): continue
                base = os.path.basename(w)
                if base in WRAPPERS:
                    if base in CATALOG: self.add(base, where)
                    skips = 2; continue
                if base in BASE: break
                p = (inv.expand(w) if '/' in w else None) if NAME_RX.fullmatch(base) else None
                if p and executable(p): self.add(base, where, p); break
                if '/' not in w and NAME_RX.fullmatch(base) and (base in CATALOG or which(base)): self.add(base, where); break
                if not skips: break
                skips -= 1


def adapter_files(raw):
    """The plugin's own adapter of each source and hook type in the config (the instance's adapters are in texts)."""
    out = []
    for k in ('sources', 'hooks'):
        for e in raw.get(k) or []:
            t = e.get('type') or e.get('tipo') if isinstance(e, dict) else None
            if not isinstance(t, str) or not t.replace('_', '').isalnum(): continue
            for pkg in ('sources', 'hooks', 'adapters'):
                f = os.path.join(paths.SCRIPTS, pkg, f'{t}.py')
                if os.path.isfile(f) and f not in out: out.append(f)
    return out


def behavior_files(raw):
    out = []
    for b in raw.get('behaviors') or []:            # the plugin's; the instance's own behaviors are in texts
        if not isinstance(b, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,60}', b): continue
        f = os.path.join(paths.BEHAVIORS_DIR, paths.behavior_names.behavior_name(b), 'BEHAVIOR.md')
        if os.path.isfile(f) and f not in out: out.append(f)
    return out


def _read(f):
    real = inv.resolve(f)
    if real is None or not inv.s_isfile(f): return None
    try:
        if os.path.getsize(real) > inv.TEXT_MAX: return None
        with open(real, encoding='utf-8', errors='replace') as fh: return fh.read()
    except OSError:
        return None


def collect(raw, workspace, texts):
    found = Found()
    for t in raw.get('tools') or []:
        if isinstance(t, dict) and t.get('kind') == 'cli' and isinstance(t.get('name'), str) and NAME_RX.fullmatch(t['name']):
            found.add(t['name'], 'config.json: tools')
    for key, val in inv.strings(raw):
        if key == 'vpn' or key.startswith(('vpn.', 'vpn[')):         # never under a credential-looking key (vpn.psk)
            if not inv.CRED_KEY.search(key.rsplit('.', 1)[-1]): found.names(val, f'config.json: {key}')
            continue
        if key.startswith('_') or inv.secret_like(key) or key in inv.DESKTOP_KEYS: continue
        where = f'config.json: {key}'
        found.text(val, lambda i, w=where: w)
        if COMMAND_KEY.search(re.sub(r'\[\d+\]$', '', key.rsplit('.', 1)[-1])): found.command(val, where)
    for name, opts in (raw.get('behavior_config') or {}).items() if isinstance(raw.get('behavior_config'), dict) else ():
        try:
            import schema
            keys = schema.command_options(name)
        except Exception:
            keys = []
        for k in keys:
            if isinstance(opts, dict) and isinstance(opts.get(k), str): found.command(opts[k], f'config.json: behavior_config.{name}.{k}')
    cfg = inv.resolve(paths.CONFIG)
    for f, text in texts:
        if inv.resolve(f) == cfg: continue
        found.text(text, lambda i, f=f: f'{f}:{i}')
    extra = [os.path.join(workspace, 'CONTEXT.md')] if workspace else []
    for f in extra + behavior_files(raw) + adapter_files(raw):
        text = _read(f)
        if text is None: continue
        label = f if f in extra else os.path.relpath(f, paths.SKILL_DIR)
        found.text(text, lambda i, label=label: f'{label}:{i}')
    return found


# ---------------------------------------------------------------- the inventory group

def venv_info(root, cited):
    cfg = _read(os.path.join(root, 'pyvenv.cfg')) or ''
    m = re.search(r'^version(?:_info)?\s*=\s*(\d+\.\d+(?:\.\d+)?)', cfg, re.M)
    pkgs = set()
    lib = os.path.join(root, 'lib')
    try: pys = [d for d in os.listdir(inv.resolve(lib)) if d.startswith('python')] if inv.s_isdir(lib) else []
    except OSError: pys = []
    for py in pys:
        sp = os.path.join(lib, py, 'site-packages')
        try: names = os.listdir(inv.resolve(sp)) if inv.s_isdir(sp) else []
        except OSError: names = []
        for n in names:
            if not n.endswith('.dist-info') or '-' not in n: continue
            name, ver = n[:-len('.dist-info')].rsplit('-', 1)
            if name.lower() in ('pip', 'setuptools', 'wheel') or not REQ_RX.fullmatch(f'{name}=={ver}'): continue
            pkgs.add(f'{name}=={ver}')
    return {'path': root, 'python': m.group(1) if m else None, 'packages': sorted(pkgs, key=str.lower)[:MAX_PACKAGES],
            'cited': cited}


def npm_local():
    """Folders of the instance (root, adapters, behaviors and one level below) with a package.json of their own."""
    out = []
    for base in (paths.ROOT, paths.ADAPTERS_DIR, paths.LOCAL_BEHAVIORS):
        if not base or not inv.s_isdir(base): continue
        try: subs = sorted(os.listdir(inv.resolve(base)))
        except OSError: subs = []
        for d in [base] + [os.path.join(base, s) for s in subs if s not in ('node_modules', 'cache', 'secrets', 'data')]:
            if any(e['path'] == d for e in out) or not inv.s_isfile(os.path.join(d, 'package.json')): continue
            out.append({'path': d, 'lock': inv.s_isfile(os.path.join(d, 'package-lock.json')),
                        'installed': inv.s_isdir(os.path.join(d, 'node_modules'))})
    return out


def group(raw, workspace, texts):
    found = collect(raw, workspace, texts)
    commands = []
    for name in sorted(found.cmds, key=str.lower):
        e = found.cmds[name]
        p = e['path'] or which(name)
        if name == 'playwright' and not p: continue          # an npm package run through npx: see "playwright" below
        c = {'name': name, 'path': p, 'origin': None, 'package': None, 'version': None, 'cited': e['cited']}
        if p:
            c['origin'], pkg = origin(p)
            if c['origin'] == 'npm-global': c['package'] = pkg
            elif c['origin'] == 'apt':
                c['package'], c['version'] = dpkg(p)
                if not c['package']: c['origin'] = 'system'
            if not c['version'] and c['origin'] != 'windows' and not e['path']:      # found in PATH, never a path the
                c['version'] = version(name, p)                                       # config wrote
        commands.append(c)
    venvs, seen = [], set()
    cands = [(p, w) for p, w in found.paths.items()]
    for base in (paths.ROOT, workspace):
        cands += [(os.path.join(base, n), [inv.show(base)]) for n in ('.venv', 'venv')] if base else []
    for p, where in cands:
        root = venv_root(p) if '/bin/' in p + '/' else (p if inv.s_isfile(os.path.join(p, 'pyvenv.cfg')) else None)
        if not root or root in seen: continue
        seen.add(root); venvs.append(venv_info(root, where))
    sdks, sdk_dir, sdk_origin = [], None, None
    dn = next((c for c in commands if c['name'] == 'dotnet' and c['path']), None)
    if dn:
        sdk_dir, sdk_origin = os.path.dirname(inv.resolve(dn['path']) or dn['path']), dn['origin']
        d = os.path.join(sdk_dir, 'sdk')
        try: sdks = sorted(n for n in os.listdir(inv.resolve(d)) if SDK_RX.fullmatch(n)) if inv.s_isdir(d) else []
        except OSError: sdks = []
    browsers = []
    if 'playwright' in found.cmds:
        d = os.path.join(inv.home(), '.cache', 'ms-playwright')
        try: names = os.listdir(inv.resolve(d)) if inv.s_isdir(d) else []
        except OSError: names = []
        browsers = sorted({b for n in names for b in BROWSERS if re.fullmatch(re.escape(b) + r'-\d+', n)})
    return {'commands': commands, 'venvs': venvs, 'dotnet': {'dir': sdk_dir, 'origin': sdk_origin, 'sdks': sdks},
            'playwright': {'cited': found.cmds.get('playwright', {}).get('cited', []), 'browsers': browsers},
            'npm_local': npm_local()}


def render(deps):
    L = ['-- Programas e ambientes (o outro computador precisa ter instalado; não vão no export)']
    if not any((deps['commands'], deps['venvs'], deps['dotnet']['sdks'], deps['playwright']['cited'], deps['npm_local'])):
        return L + ['  nenhum comando ou ambiente citado']
    for c in deps['commands']:
        cited = 'citado em ' + ', '.join(inv.show(w) for w in c['cited'])
        if not c['path']: L.append(f'  {c["name"]}: NÃO EXISTE aqui  ({cited})'); continue
        src = ORIGIN_TEXT.get(c['origin'], c['origin']) + (f': {c["package"]}' if c['package'] else '')
        L.append(f'  {c["name"]}: {inv.show(c["path"])}  {c["version"] or "versão ?"} ({src})  ({cited})')
    for v in deps['venvs']:
        L.append(f'  venv {inv.show(v["path"])}: Python {v["python"] or "?"}, {len(v["packages"])} biblioteca(s)  '
                 f'(citado em {", ".join(inv.show(w) for w in v["cited"])})')
    if deps['dotnet']['sdks']:
        L.append(f'  SDK .NET em {inv.show(deps["dotnet"]["dir"])}: {", ".join(deps["dotnet"]["sdks"])}')
    if deps['playwright']['cited']:
        L.append('  navegadores do Playwright: ' + (', '.join(deps['playwright']['browsers']) or 'nenhum baixado aqui'))
    for n in deps['npm_local']:
        L.append(f'  package.json da instância: {inv.show(n["path"])} ('
                 + ('node_modules instalado' if n['installed'] else 'sem node_modules') + ')')
    return L


def counts(deps):
    """What the clear manifest (beside the package, readable by anyone with the folder) may say: numbers only."""
    return {'commands': len(deps['commands']), 'missing_here': sum(1 for c in deps['commands'] if not c['path']),
            'venvs': len(deps['venvs']), 'dotnet_sdks': len(deps['dotnet']['sdks']), 'npm_local': len(deps['npm_local'])}


# ---------------------------------------------------------------- the restore: bootstrap.sh

def install_hint(c):
    """The command (or the sentence) that installs a program, from where it came at the origin and the catalog."""
    name, org, cat = c['name'], c.get('origin'), CATALOG.get(c['name']) or {}
    pkg = c.get('package') if isinstance(c.get('package'), str) and PKG_RX.fullmatch(c['package']) else None
    # a catalog program that lives in ~/.local/bin (the link an installer leaves there) is installed, not copied
    if org == 'local-bin' and not (cat.get('cmd') or cat.get('apt')):
        return 'script de ~/.local/bin: copie do computador de origem (não é instalado por aqui)'
    if org == 'windows': return 'programa do Windows: instale no Windows e confira o PATH do WSL'
    if org == 'npm-global' and pkg: return f'npm install -g {pkg}'
    if org == 'nvm': return 'nvm install --lts  # o Node vinha do nvm (github.com/nvm-sh/nvm)'
    if org == 'pipx': return f'pipx install {name}'
    if org == 'venv': return 'vem com o venv em que estava (veja os venvs abaixo)'
    if org == 'snap' and not cat.get('cmd'): return f'sudo snap install {name}'
    if cat.get('cmd'): return cat['cmd']
    if cat.get('apt'): return f'sudo apt-get install -y {cat["apt"]}'      # the catalog's name, not a versioned one
    if org == 'apt' and pkg: return f'sudo apt-get install -y {pkg}'
    return f'instale como no computador de origem ({ORIGIN_TEXT.get(org, "origem desconhecida")})'


def requirements(packages):
    """requirements.txt from the inventory's name==version list. A local build (+cu121...) keeps the public version;
    the original goes in a comment, since it needs the maker's index."""
    out = []
    for p in packages or []:
        m = REQ_RX.fullmatch(p) if isinstance(p, str) else None
        if not m: continue
        if m.group(3): out.append(f'# na origem: {p} (build local: confira o índice do fabricante, --extra-index-url)')
        out.append(f'{m.group(1)}=={m.group(2)}')
    return '\n'.join(out) + ('\n' if out else '')


HEAD = r'''#!/usr/bin/env bash
# Bootstrap da instância %(name)s neste computador. Gerado pelo agent.py --restore em %(when)s.
#
#   bash bootstrap.sh             só confere: mostra o que já existe, o que falta e o comando de cada item
#   bash bootstrap.sh --install   também recria os venvs e roda o npm nas pastas da instância com package.json
#
# Pacote do sistema (apt, sudo), instalador baixado da rede e pacote global do npm nunca são instalados por aqui:
# o comando aparece para você rodar. Pode rodar quantas vezes quiser: o que já existe fica como está.
set -u
INSTALL=0; LOGINS=1
for a in "$@"; do
  case "$a" in
    --install) INSTALL=1 ;;
    --sem-logins) LOGINS=0 ;;
    *) echo "uso: bash bootstrap.sh [--install]" >&2; exit 2 ;;
  esac
done
ok=0; missing=0
say_ok() { ok=$((ok + 1)); printf '  ok     %%s\n' "$1"; }
say_missing() { missing=$((missing + 1)); printf '  FALTA  %%s\n         instalar: %%s\n' "$1" "$2"; }
have() { command -v "$1" >/dev/null 2>&1 || { [ -n "$2" ] && [ -x "$2" ]; }; }
check_cmd() { if have "$1" "$2"; then say_ok "$3"; else say_missing "$3" "$4"; fi; }
check_glob() { if compgen -G "$1" >/dev/null; then say_ok "$2"; else say_missing "$2" "$3"; fi; }
venv_ok() {  # path, requirements file. A venv left half made is not ok: the mark of a run that did not end, or
  # libraries wanted and no pip (python -m venv without ensurepip leaves bin/python and fails). Looked at, never run
  [ -x "$1/bin/python" ] && [ -f "$1/pyvenv.cfg" ] && [ ! -e "$1/.bootstrap-incompleto" ] \
    && { [ ! -s "$2" ] || [ -x "$1/bin/pip" ]; }
}
check_venv() {  # path, requirements file, python wanted (3.12), label, manual command
  if venv_ok "$1" "$2"; then say_ok "$4"; return; fi
  if [ "$INSTALL" != 1 ]; then say_missing "$4" "$5"; return; fi
  local py=python3; [ -n "$3" ] && command -v "python$3" >/dev/null 2>&1 && py="python$3"
  printf '  criando %%s com %%s\n' "$4" "$py"
  if mkdir -p "$1" && : > "$1/.bootstrap-incompleto" && "$py" -m venv "$1" \
     && { [ ! -s "$2" ] || "$1/bin/pip" install -r "$2"; } && rm -f "$1/.bootstrap-incompleto"; then say_ok "$4"
  else say_missing "$4" "$5"; fi
}
check_npm() {  # folder, npm subcommand, label
  if [ -d "$1/node_modules" ]; then say_ok "$3"; return; fi
  if [ "$INSTALL" = 1 ] && command -v npm >/dev/null 2>&1 && (cd "$1" && npm "$2"); then say_ok "$3"
  else say_missing "$3" "(cd $1 && npm $2)"; fi
}

echo '== BOOTSTRAP %(name)s: programas e ambientes que o agente usava no computador de origem'
'''
TAIL = r'''
echo
printf '%%s ok, %%s faltando\n' "$ok" "$missing"
if [ "$missing" -gt 0 ] && [ "$INSTALL" != 1 ]; then
  echo "Venvs e node_modules da instância: bash $0 --install. Pacotes do sistema: rode você os comandos acima."
fi
[ "$missing" -eq 0 ]
'''


def bootstrap(deps, logins, name, when, map_path, req_dir):
    """(text of bootstrap.sh, {requirements file name: text}). map_path turns an origin path into this computer's.
    Everything that came from the package is validated or quoted: the script never runs a text from it, and the check
    runs no file at a path that came from it; only --install runs something, the venv and npm lines built here."""
    q = shlex.quote
    L, files = [HEAD % {'name': name, 'when': when}], {}

    def path(p):
        return map_path(p) if isinstance(p, str) and p.startswith('/') and '\n' not in p else None

    for c in deps.get('commands') or []:
        if not isinstance(c, dict) or not isinstance(c.get('name'), str) or not NAME_RX.fullmatch(c['name']): continue
        org = c.get('origin')
        at = path(c.get('path')) if org in ('dotnet-install', 'local-bin', 'home', 'nvm', 'npm-global', 'pipx', 'venv') else None
        was = ', '.join(x for x in (str(c.get('version') or '')[:60], ORIGIN_TEXT.get(org, '')) if x)
        label = c['name'] + (f' (na origem: {was})' if was else ' (na origem também faltava)' if not c.get('path') else '')
        L.append(f'check_cmd {q(c["name"])} {q(at or "")} {q(label)} {q(install_hint(c))}')
    dn = deps.get('dotnet') or {}
    sdk_dir = path(dn.get('dir'))
    user_sdk = dn.get('origin') == 'dotnet-install'              # under the HOME (dotnet-install), not a system package
    for ch in sorted({'.'.join(s.split('.')[:2]) for s in dn.get('sdks') or [] if isinstance(s, str) and SDK_RX.fullmatch(s)}):
        if not sdk_dir: break
        how = (f'curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel {ch} --install-dir {q(sdk_dir)}'
               if user_sdk else f'sudo apt-get install -y dotnet-sdk-{ch}')
        L.append(f'check_glob {q(os.path.join(sdk_dir, "sdk", ch + ".*"))} {q(f"SDK .NET {ch} em {sdk_dir}")} {q(how)}')
    pw = deps.get('playwright') or {}
    for b in [b for b in pw.get('browsers') or [] if isinstance(b, str) and b in BROWSERS] or (['chromium'] if pw.get('cited') else []):
        L.append(f'check_glob "$HOME"/.cache/ms-playwright/{b}-\'*\' {q(f"navegador do Playwright: {b}")} '
                 + q(f'npx playwright install {BROWSERS[b]}'))
    for i, v in enumerate(deps.get('venvs') or []):
        root = path(v.get('path')) if isinstance(v, dict) else None
        if not root: continue
        py = v.get('python') if isinstance(v.get('python'), str) and re.fullmatch(r'\d+\.\d+(\.\d+)?', v['python']) else ''
        fname = f'venv-{i + 1}-{re.sub(r"[^A-Za-z0-9]+", "-", os.path.basename(root)).strip("-") or "venv"}.txt'
        files[fname] = requirements(v.get('packages'))
        req = os.path.join(req_dir, fname)
        n = sum(1 for x in files[fname].splitlines() if not x.startswith('#'))
        manual = f'python3 -m venv {q(root)}' + (f' && {q(root + "/bin/pip")} install -r {q(req)}' if n else '')
        L.append(f'check_venv {q(root)} {q(req)} {q(".".join(py.split(".")[:2]))} '
                 f'{q(f"venv {root} (Python {py or chr(63)}, {n} biblioteca(s))")} {q(manual)}')
    for n in deps.get('npm_local') or []:
        d = path(n.get('path')) if isinstance(n, dict) else None
        if d: L.append(f'check_npm {q(d)} {"ci" if n.get("lock") else "install"} {q(f"node_modules de {d}")}')
    L.append('if [ "$LOGINS" = 1 ]; then')
    L.append("  echo; echo 'Logins a refazer neste computador:'")
    for e in logins or []:
        if isinstance(e, dict): L.append('  printf \'  %s\\n\' ' + q(f'{e.get("what")}: {e.get("how")}'))
    L.append('fi')
    return '\n'.join(L) + '\n' + TAIL % {}, files

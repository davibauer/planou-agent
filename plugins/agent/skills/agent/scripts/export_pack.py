#!/usr/bin/env python3
"""`agent.py <instance> --export`: takes the instance to another computer (PLN1214, delivery 3 of "take an employee to
another computer"). The restore is export_restore.py. Planou is not told here (the computer swap in Planou comes in
deliveries 4 to 6): this is local only.

  agent.py <inst> --export [--out <folder>] [--passphrase-file <file>] [--sem-passagem]
  agent.py <inst> --export --to-key <public key> --upload <move id> [--sem-passagem]   (the hosted move: export_upload.py)

In order, and nothing written before the checks pass:
  1. checks: the passphrase file (600 or 400, folder 700, like the daily copy of Planou), gpg, the destination folder
     (--out, else AGENT_EXPORT_DEST, else the Drive folder of the daily copy plus agentes/) and the handoff: data/handoff.md
     (a link is followed) written in the last HANDOFF_MAX_H hours, or --sem-passagem (a warning). The plugin has no
     mechanism that asks the session for a handoff (the daily rotation and `team <agent> new` only drop the pointer), so
     the session writes it before calling the export (SKILL.md);
  2. the inventory (export_inventory.inventory, the --export --dry one) says what goes; a root on a drive that did not
     answer stops the export;
  3. `runner.sh <inst> stop`, which leaves cache/runner/runner.stopped (stop_guard.py never relaunches it); the mark is
     written here when the stop could not, and a runner still alive stops the export;
  4. the package, streamed: tarfile -> gzip -> gpg --symmetric AES256 (the flags of the daily copy, state-backup.sh
     gpg_base), with no clear file on disk: the files go from their places, the patches and the manifest from memory;
     the ciphertext lands in a 0700 work folder, is copied to <dest>/.<name>.tmp, read back with its sha256 checked,
     renamed to <inst>-AAAAMMDD-HHMM.tar.gz.gpg and the clear manifest <inst>-AAAAMMDD-HHMM.json goes beside it (roots,
     counts, logins to redo and pinned paths by kind: no values, no file names);
  5. data/moved.json (when, from which host, which file), only after the package checked out, so it never goes in it.

What goes (members of the tar):
  instance/   the instance folder minus cache/ (and an old data/moved.json)
  workspace/  the workspace, its link followed, without files above 20 MB (counted)
  memory/     the Claude Code memory of the session cwd, when it is not inside the workspace
  creds/<n>   the credential files outside the folder that the config cites, and the machine ones the instance uses
              (~/.git-credentials, gh, az, aws, kube, work-inbox profile; az without extensions and logs)
  repos/      per repository and worktree: a patch of the uncommitted changes (tracked diff plus the untracked files
              not ignored, up to 20 MB each) and a git bundle of the commits no remote has
  export/manifest.json   what the restore needs: the HOME, the roots, the links (never stored as links in the tar), the
              repositories with remote (credential stripped), branch and commit
Never transcripts nor browser profiles. Links are never followed into a drive that did not answer (probe_drives) and
the walk never stats through a link (scandir with follow_symlinks=False). Config values are never printed.

Exit: 0 ok; 1 instance missing; 2 usage; 3 destination unavailable; 4 passphrase; 5 package; 6 copy to the destination;
7 runner did not stop; 8 handoff missing or old; 9 a root on a drive that did not answer.
"""
import gzip, hashlib, io, json, os, re, shutil, socket, stat, subprocess, sys, tarfile, tempfile, time
from datetime import datetime

import paths
import export_inventory as inv
import export_vault
import export_deps

FORMAT = 1
DEST_DEFAULT = '/mnt' '/g/My Drive/Planou-backup/agentes'      # the daily copy's Drive folder (state-backup.sh)
PASS_DEFAULT = '~/.config/planou-backup/passphrase'               # the daily copy's passphrase (one secret, kept safe)
HANDOFF_MAX_H = float(os.environ.get('AGENT_EXPORT_HANDOFF_MAX_H') or 4)
READBACK_DELAY = float(os.environ.get('AGENT_EXPORT_READBACK_DELAY') or 30)
FILE_MAX = inv.MEDIA_MIN             # 20 MB: workspace media and untracked files above it stay out (counted)
GPG_BASE = ['--batch', '--quiet', '--pinentry-mode', 'loopback', '--no-symkey-cache']
GPG_SYM = ['--symmetric', '--cipher-algo', 'AES256', '--s2k-digest-algo', 'SHA512', '--compress-algo', 'none']
AZ_SKIP = {'cliextensions', 'logs', 'commands', 'telemetry'}
GIT_ENV = {'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0',
           'GIT_SSH_COMMAND': os.environ.get('GIT_SSH_COMMAND') or 'ssh -o BatchMode=yes'}   # never waits for a prompt
# The patch never depends on the user's gitconfig (diff.noprefix, color.ui=always, an external diff or textconv,
# diff.relative would each make it fail to apply on the other computer).
DIFF = ['diff', '--binary', '--no-color', '--no-ext-diff', '--no-textconv', '--no-relative', '--src-prefix=a/',
        '--dst-prefix=b/']


class Fail(Exception):
    def __init__(self, code, msg):
        super().__init__(msg); self.code = code


def work_base():
    return os.path.join(os.path.expanduser(os.environ.get('XDG_CACHE_HOME') or '~/.cache'), 'agent-export')


def new_work(prefix):
    base = work_base()
    os.makedirs(base, mode=0o700, exist_ok=True); os.chmod(base, 0o700)
    return tempfile.mkdtemp(prefix=prefix, dir=base)


def check_pass(p):
    """state-backup.sh check_pass: present, not empty, 600 or 400, its folder 700. Only stat: never read here."""
    if not os.path.isfile(p) or not os.path.getsize(p):
        raise Fail(4, f'senha ausente em {inv.show(p)} (a da cópia diária: scripts/state-backup.sh init no Planou; '
                      'ou --passphrase-file <arquivo>)')
    fm, dm = stat.S_IMODE(os.stat(p).st_mode), stat.S_IMODE(os.stat(os.path.dirname(os.path.abspath(p))).st_mode)
    if fm not in (0o600, 0o400): raise Fail(4, f'a senha em {inv.show(p)} precisa de permissão 600 (está {fm:o})')
    if dm != 0o700: raise Fail(4, f'a pasta da senha precisa de permissão 700 (está {dm:o})')


class Gpg:
    """A gpg home of its own (0700, no clear data in it: no keyring, only the agent's sockets), removed with the agent
    it starts (gpgconf --kill) on close. Its path stays short: the agent's socket path has a 108-character limit, and
    without /run/user (a container, a user namespace) the socket lives right in the home."""
    def __init__(self):
        base = work_base()
        os.makedirs(base, mode=0o700, exist_ok=True)
        if len(base) > 70: base = '/tmp'
        self.home = tempfile.mkdtemp(prefix='g.' if base != '/tmp' else 'agent-export-g.', dir=base)

    def cmd(self, *args):
        return ['gpg', '--homedir', self.home, *GPG_BASE, *args]

    def close(self):
        try: subprocess.run(['gpgconf', '--homedir', self.home, '--kill', 'gpg-agent'], capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError): pass
        shutil.rmtree(self.home, ignore_errors=True)


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


def retry(fn):
    """The Drive for desktop answers reads of a file it is still uploading with errors: 6 tries (state-backup retry)."""
    for i in range(6):
        try:
            if fn(): return True
        except OSError: pass
        if i < 5: time.sleep(READBACK_DELAY)
    return False


def git(repo, *args, binary=False, ok=(0,)):
    try:
        r = subprocess.run(['git', '--no-optional-locks', '-C', repo, *args], capture_output=True, timeout=300,
                           stdin=subprocess.DEVNULL, env={**os.environ, **GIT_ENV})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode not in ok: return None
    return r.stdout if binary else r.stdout.decode('utf-8', 'replace')


# ---------------------------------------------------------------- the tar stream

class Packer:
    """tarfile ('w|', PAX) -> gzip (level 3, like the daily copy) -> the file object given (gpg's stdin). Regular files
    and folders only: a link is recorded in self.links and made again by the restore."""
    def __init__(self, out):
        self.gz = gzip.GzipFile(fileobj=out, mode='wb', compresslevel=3, mtime=0)
        self.tar = tarfile.open(fileobj=self.gz, mode='w|', format=tarfile.PAX_FORMAT)
        self.counts, self.links = {}, []
        self.unreadable = 0

    def close(self):
        self.tar.close(); self.gz.close()

    def _count(self, label, n):
        c = self.counts.setdefault(label, {'files': 0, 'bytes': 0})
        c['files'] += 1; c['bytes'] += n

    def add_bytes(self, name, data, mode=0o600, mtime=None, label=None):
        ti = tarfile.TarInfo(name); ti.size, ti.mode, ti.mtime = len(data), mode, int(mtime or time.time())
        self.tar.addfile(ti, io.BytesIO(data))
        if label: self._count(label, len(data))

    def _dir(self, name, st):
        ti = tarfile.TarInfo(name); ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, stat.S_IMODE(st.st_mode), int(st.st_mtime)
        self.tar.addfile(ti)

    def _file(self, name, path, st, label):
        try:
            with open(path, 'rb') as f: data = f.read()      # whole: a file that changes meanwhile still packs whole
        except OSError:
            self.unreadable += 1; return
        self.add_bytes(name, data, stat.S_IMODE(st.st_mode), st.st_mtime, label)

    def add_path(self, label, arc, src, skip=(), media=None):
        """src (its top already resolved by the caller) as arc. Folders walked with scandir, never through a link (a
        link inside is recorded, not followed or stat'ed). `skip`: relative paths left out. `media`: a dict that counts
        the files above FILE_MAX left out."""
        try: st = os.lstat(src)
        except OSError: return False
        if stat.S_ISREG(st.st_mode):
            self._file(arc, src, st, label); return True
        if not stat.S_ISDIR(st.st_mode): return False
        self._dir(arc, st)
        stack = ['']
        while stack:
            rel = stack.pop()
            try: entries = sorted(os.scandir(os.path.join(src, rel)), key=lambda e: e.name)
            except OSError:
                self.unreadable += 1; continue
            for e in entries:
                r = os.path.join(rel, e.name) if rel else e.name
                if r in skip: continue
                if label == 'credentials' and not rel and e.name in AZ_SKIP and os.path.basename(src) == '.azure': continue
                try: est = e.stat(follow_symlinks=False)
                except OSError:
                    self.unreadable += 1; continue
                if stat.S_ISLNK(est.st_mode):
                    try: self.links.append({'root': arc, 'rel': r, 'target': os.readlink(e.path)})
                    except OSError: self.unreadable += 1
                elif stat.S_ISDIR(est.st_mode):
                    self._dir(f'{arc}/{r}', est); stack.append(r)
                elif stat.S_ISREG(est.st_mode):
                    if media is not None and est.st_size > FILE_MAX:
                        media['files'] += 1; media['bytes'] += est.st_size; continue
                    self._file(f'{arc}/{r}', e.path, est, label)
        return True


# ---------------------------------------------------------------- repositories

def untracked_patch(top, skipped):
    """Patch of the untracked files not ignored (git diff --no-index against /dev/null, one by one: the user's index is
    never touched, unlike `git add -N`). Files above FILE_MAX are counted in `skipped`."""
    out = b''
    names = (git(top, 'ls-files', '--others', '--exclude-standard', '-z') or '').split('\0')
    for rel in sorted(n for n in names if n):
        p = os.path.join(top, rel)
        try: st = os.lstat(p)
        except OSError: continue
        if not stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode): continue
        if st.st_size > FILE_MAX:
            skipped['files'] += 1; skipped['bytes'] += st.st_size; continue
        d = git(top, *DIFF, '--no-index', '--', '/dev/null', rel, binary=True, ok=(0, 1))
        if d: out += d
    return out


def repo_state(path, skipped):
    """(patch bytes, bundle bytes or b'', unpushed count) of a working tree."""
    patch = (git(path, *DIFF, 'HEAD', binary=True) or b'') + untracked_patch(path, skipped)
    n = (git(path, 'rev-list', '--count', 'HEAD', '--not', '--remotes') or '0').strip()
    unpushed = int(n) if n.isdigit() else 0
    bundle = b''
    if unpushed:
        has_remote = bool((git(path, 'remote') or '').strip())
        bundle = git(path, 'bundle', 'create', '-', 'HEAD', *(['--not', '--remotes'] if has_remote else []),
                     binary=True) or b''
    return patch, bundle, unpushed


def pack_repos(pk, repos, warn):
    """Repositories of the inventory (session.cwd and repos[].path) and their worktrees, into pk; the manifest list."""
    out, skipped = [], {'files': 0, 'bytes': 0}
    for i, r in enumerate(repos):
        if r.get('stuck'): continue
        if not r.get('exists') or not r.get('git'):
            if r.get('exists'): warn.append(f'{r["role"]}: pasta sem git, não vai (copie à mão se precisar)')
            continue
        top = r['top']
        if not r.get('commit_full'):
            warn.append(f'{r["role"]}: repositório sem commit, não vai'); continue
        e = {'path': top, 'role': r['role'], 'branch': None if r.get('branch') == 'HEAD' else r.get('branch'),
             'commit': r['commit_full'], 'urls': r.get('urls') or {}, 'worktrees': []}
        patch, bundle, e['unpushed'] = repo_state(top, skipped)
        if patch: pk.add_bytes(f'repos/{i}.patch', patch, label='repos'); e['patch'] = f'repos/{i}.patch'
        if bundle: pk.add_bytes(f'repos/{i}.bundle', bundle, label='repos'); e['bundle'] = f'repos/{i}.bundle'
        for j, w in enumerate(r.get('worktrees') or []):
            if w.get('stuck') or w.get('prunable') or not inv.s_isdir(w.get('path') or ''):
                if w.get('stuck'): warn.append(f'worktree {inv.show(w["path"])}: disco sem resposta, não vai')
                continue
            we = {'path': w['path'], 'branch': w.get('branch'), 'commit': w.get('commit_full') or w.get('commit')}
            patch, bundle, we['unpushed'] = repo_state(w['path'], skipped)
            if patch: pk.add_bytes(f'repos/{i}-{j}.patch', patch, label='repos'); we['patch'] = f'repos/{i}-{j}.patch'
            if bundle: pk.add_bytes(f'repos/{i}-{j}.bundle', bundle, label='repos'); we['bundle'] = f'repos/{i}-{j}.bundle'
            e['worktrees'].append(we)
        out.append(e)
    if skipped['files']:
        warn.append(f'{skipped["files"]} arquivo(s) sem commit acima de 20 MB ficaram fora dos patches '
                    f'({inv.human(skipped["bytes"])})')
    return out


# ---------------------------------------------------------------- export steps

def handoff_state(sem_passagem):
    f = inv.resolve(os.path.join(paths.DATA_DIR, 'handoff.md'))  # a link into the workspace, never into a stuck drive
    try: st = os.stat(f) if f else None
    except OSError: st = None
    age = None if st is None or not st.st_size else (time.time() - st.st_mtime) / 3600
    fresh = age is not None and age <= HANDOFF_MAX_H
    if not fresh and not sem_passagem:
        why = 'não existe' if age is None else f'tem {age:.1f} h'.replace('.', ',')
        raise Fail(8, f'a passagem data/handoff.md {why} (precisa ter menos de {HANDOFF_MAX_H:g} h): peça à sessão '
                      'uma passagem nova (o que está em andamento, o que falta, onde parou) e rode de novo, ou use '
                      '--sem-passagem')
    return {'fresh': fresh, 'age_h': None if age is None else round(age, 1)}


def runner_alive():
    try: pid = open(os.path.join(paths.RUNNER_DIR, 'runner.pid')).read().strip()
    except OSError: return None
    if not pid.isdigit(): return None
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f: cmd = f.read().split(b'\0')
        with open(f'/proc/{pid}/stat') as f: state = f.read().rsplit(')', 1)[1].split()[0]
    except OSError: return None
    return pid if state != 'Z' and any(c.endswith(b'runner.sh') for c in cmd) and paths.NAME.encode() in cmd else None


def stop_runner():
    """runner.sh <inst> stop (it writes runner.stopped even with no runner up); the mark is written here when it could
    not, as provisioner.mark_stopped does. A runner still alive afterwards is a Fail. RUNNER_STOP_NOTICE=0: no delayed
    session_closed from here, since the other computer may bring the agent up within its grace (PLN1305)."""
    script = os.path.join(paths.SCRIPTS, 'runner.sh')
    try:
        p = subprocess.run(['bash', script, paths.NAME, 'stop'], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=120, env=dict(os.environ, RUNNER_STOP_NOTICE='0'))
        msg = (p.stdout.strip().splitlines() or [''])[-1]
    except (OSError, subprocess.SubprocessError) as e:
        msg = e.__class__.__name__
    mark = os.path.join(paths.RUNNER_DIR, 'runner.stopped')
    if not os.path.exists(mark):
        os.makedirs(paths.RUNNER_DIR, exist_ok=True)
        with open(mark, 'w') as f: f.write(time.strftime('%Y-%m-%dT%H:%M:%S') + '\n')
    pid = runner_alive()
    if pid: raise Fail(7, f'o runner (pid {pid}) não parou: {msg}; pare pela sessão e rode de novo')
    return msg


def plan(raw, inventory, warn):
    """The roots to pack, from the inventory: [(label, arc, resolved source, original path, extra)]."""
    if inventory['stuck_drives']:
        d, c = inventory['desktop'], inventory['credentials']
        stuck = [x for x in [d['workspace'] or {}, d['memory']] + d['repos'] + c['cited'] if x.get('stuck')]
        if stuck:
            raise Fail(9, f'disco sem resposta ({", ".join(inventory["stuck_drives"])}) com parte do agente: rode de novo '
                          'quando ele voltar')
    roots = []
    ws = inventory['desktop']['workspace']
    root_real = inv.resolve(paths.ROOT)
    if ws and ws.get('exists'):
        real = inv.resolve(ws['path'])
        if real == root_real or real.startswith(root_real + os.sep): ws = None   # already inside the instance
        else: roots.append(('workspace', 'workspace', real, ws['path']))
    mem = inventory['desktop']['memory']
    if mem.get('exists') and not mem['in_workspace']:
        roots.append(('memory', 'memory', inv.resolve(mem['path']), mem['path']))
        if mem['shared_with']:
            warn.append(f'a memória do Claude Code é dividida com {", ".join(mem["shared_with"])}: vai inteira')
    creds = []
    for e in inventory['credentials']['cited']:
        if e['credential'] and e.get('exists'):
            creds.append({'path': e['path'], 'why': e['key'], 'machine': False})
    for e in inventory['credentials']['machine']:
        if e.get('exists', True) and inv.s_exists(e['path']):
            creds.append({'path': e['path'], 'why': e['what'], 'machine': True})
    if any(c['machine'] and c['why'] in ('git', 'az', 'aws') for c in creds):
        warn.append('~/.git-credentials e os caches do az e do aws são da máquina (servem a todas as instâncias): no '
                    'destino nunca sobrescrevem o que já existe')
    return root_real, ws, mem, roots, creds


def internal_manifest(raw, inventory, ws, mem, creds, repos, links, handoff, root_real):
    return {'format': FORMAT, 'kind': 'agent-export', 'instance': paths.NAME, 'created': datetime.now().isoformat(timespec='seconds'),
            'host': socket.gethostname(), 'home': inv.home(), 'root': paths.ROOT, 'root_real': root_real,
            'legacy': inventory['config']['legacy'],
            'workspace': {'path': ws['path'], 'real': inv.resolve(ws['path'])} if ws else None,
            'memory': {'path': mem['path'], 'project': mem['project'], 'cwd': mem['cwd'],
                       'in_workspace': mem['in_workspace'], 'link_to': mem.get('link_to'),
                       'packed': bool(mem.get('exists') and not mem['in_workspace'])} if mem.get('exists') else None,
            'creds': creds, 'repos': repos, 'links': links, 'handoff': handoff,
            'login_again': inventory['credentials']['login_again'], 'pinned': inventory['pinned'],
            'deps': inventory['dependencies'],       # what the restore's bootstrap checks and installs (PLN1234)
            **export_vault.manifest()}


def clear_manifest(inventory, counts, media, repos, handoff, name, size, sha, warn):
    kinds = {}
    for p in inventory['pinned']: kinds[p['kind']] = kinds.get(p['kind'], 0) + 1
    roots = {k: dict(v) for k, v in counts.items()}
    if 'workspace' in roots: roots['workspace'].update(media_left_files=media['files'], media_left_bytes=media['bytes'])
    return {'format': FORMAT, 'kind': 'agent-export', 'instance': paths.NAME,
            'created': datetime.now().isoformat(timespec='seconds'), 'file': name, 'bytes': size, 'sha256': sha,
            'roots': roots,
            'repos': {'count': len(repos), 'worktrees': sum(len(r['worktrees']) for r in repos),
                      'with_changes': sum(1 for r in repos for x in [r, *r['worktrees']] if x.get('patch')),
                      'unpushed': sum(1 for r in repos for x in [r, *r['worktrees']] if x.get('unpushed'))},
            'handoff': handoff, 'login_again': [{'what': e['what'], 'how': e['how']} for e in inventory['credentials']['login_again']],
            'pinned': kinds, 'dependencies': export_deps.counts(inventory['dependencies']), 'warnings': len(warn)}


def package(gpg, passfile, out_path, build):
    """Runs build(packer) streaming into gpg --symmetric; True when tar, gzip and gpg all ended well."""
    with open(out_path, 'wb') as out:
        p = subprocess.Popen(gpg.cmd('--passphrase-file', passfile, *GPG_SYM, '-o', '-'), stdin=subprocess.PIPE,
                             stdout=out, stderr=subprocess.PIPE)
        err = None
        try:
            pk = Packer(p.stdin)
            build(pk)
            pk.close()
        except (OSError, ValueError, tarfile.TarError) as e:
            err = e
        try: p.stdin.close()
        except OSError: pass
        gerr = p.stderr.read().decode('utf-8', 'replace').strip()
        rc = p.wait()
    if err or rc != 0 or not os.path.getsize(out_path):
        raise Fail(5, f'falha montando o pacote ({err.__class__.__name__ if err else "gpg"}: {gerr[:200] or rc})')
    return pk


def builder(raw, inventory, root_real, ws, mem, roots, creds, handoff, media, state, warn):
    """What goes in the package, as build(packer): the same for the Drive and for the hosted move (export_upload.py)."""
    def build(pk):
        pk.add_path('instance', 'instance', root_real, skip={'cache', os.path.join('data', 'moved.json'), os.path.join('data', 'planou-moved.json')})
        for label, arc, src, _orig in roots:
            pk.add_path(label, arc, src, media=media if label == 'workspace' else None)
        for k, c in enumerate(creds):
            c['arc'] = f'creds/{k}'
            real = inv.resolve(c['path'])
            c['kind'] = 'dir' if os.path.isdir(real) else 'file'
            pk.add_path('credentials', c['arc'], real)
        state['repos'] = pack_repos(pk, inventory['desktop']['repos'], warn)
        if pk.unreadable: warn.append(f'{pk.unreadable} arquivo(s) ou pasta(s) ilegíveis ficaram fora')
        man = internal_manifest(raw, inventory, ws, mem, creds, state['repos'], pk.links, handoff, root_real)
        pk.add_bytes('export/manifest.json', json.dumps(man, ensure_ascii=False, indent=1).encode())
    return build


def read_config():
    try:
        with open(inv.resolve(paths.CONFIG), encoding='utf-8') as f: raw = json.load(f)
        if not isinstance(raw, dict): raise ValueError
    except (OSError, ValueError):
        raise Fail(5, f'{os.path.basename(paths.CONFIG)} ilegível: corrija antes de levar a instância')
    return raw


def check_instance():
    if not inv.s_isfile(paths.CONFIG or ''):
        insts = paths.instances()
        raise Fail(1, f'instancia {paths.NAME} nao existe (sem config em {paths.ROOT}); instancias: '
                      + (', '.join(insts) if insts else 'nenhuma'))


def deliver(local, dest, name, manifest):
    """Into the destination as a hidden .tmp, read back with its sha256 checked, renamed; then the clear manifest."""
    sha, size = sha256(local), os.path.getsize(local)
    tmp = os.path.join(dest, f'.{name}.tmp')
    try: shutil.copyfile(local, tmp)
    except OSError as e:
        try: os.remove(tmp)
        except OSError: pass
        raise Fail(6, f'falha copiando para {dest} ({e.__class__.__name__})')
    if not retry(lambda: sha256(tmp) == sha):
        os.remove(tmp); raise Fail(6, 'o sha256 da cópia no destino difere do pacote')
    if not retry(lambda: os.replace(tmp, os.path.join(dest, name)) or True):
        os.remove(tmp); raise Fail(6, 'falha renomeando o pacote no destino')
    base = name[:-len('.tar.gz.gpg')]
    manifest.update(bytes=size, sha256=sha)
    mtmp = os.path.join(dest, f'.{base}.json.tmp')
    with open(mtmp, 'w', encoding='utf-8') as f: json.dump(manifest, f, ensure_ascii=False, indent=1)
    if not retry(lambda: os.replace(mtmp, os.path.join(dest, base + '.json')) or True):
        raise Fail(6, 'falha gravando o manifesto no destino')
    return os.path.join(dest, name), size, sha


def free_name(dest):
    stamp = datetime.now().strftime('%Y%m%d-%H%M')
    name, n = f'{paths.NAME}-{stamp}.tar.gz.gpg', 1
    while os.path.lexists(os.path.join(dest, name)) or os.path.lexists(os.path.join(dest, f'.{name}.tmp')):
        n += 1; name = f'{paths.NAME}-{stamp}-{n}.tar.gz.gpg'
    return name


def parse(rest):
    opts = {'out': None, 'passfile': None, 'sem_passagem': False}
    args = [a for a in rest if a != '--export']
    i = 0
    while i < len(args):
        a = args[i]
        if a in ('--out', '--passphrase-file') and i + 1 < len(args):
            opts['out' if a == '--out' else 'passfile'] = os.path.abspath(os.path.expanduser(args[i + 1])); i += 2; continue
        if a == '--sem-passagem': opts['sem_passagem'] = True; i += 1; continue
        raise Fail(2, f'uso: agent.py {paths.NAME} --export [--out <pasta>] [--passphrase-file <arquivo>] [--sem-passagem] '
                      f'(ou --export --dry [--json]); argumento desconhecido: {a}')
    return opts


def export(opts):
    inv.probe_drives()                                   # before any path that may cross a link into a drive
    check_instance()
    passfile = opts['passfile'] or os.path.expanduser(PASS_DEFAULT)
    check_pass(passfile)
    if not shutil.which('gpg'): raise Fail(5, 'gpg não instalado (sudo apt install gnupg)')
    dest = opts['out'] or os.environ.get('AGENT_EXPORT_DEST') or DEST_DEFAULT
    if inv.resolve(dest) is None:
        raise Fail(3, f'destino indisponível: o disco de {dest} não respondeu (o Google Drive está montado? ou --out <pasta>)')
    try:
        os.makedirs(dest, exist_ok=True)
        probe = os.path.join(dest, f'.write-test-{os.getpid()}')
        open(probe, 'w').close(); os.remove(probe)
    except OSError as e:
        raise Fail(3, f'destino indisponível: {dest} ({e.__class__.__name__}; o Google Drive está montado? ou --out <pasta>)')
    warn = []
    handoff = handoff_state(opts['sem_passagem'])
    if not handoff['fresh']:
        warn.append('sem passagem nova (--sem-passagem): a sessão do outro computador começa sem o resumo do que estava em andamento')
    raw = read_config()
    inventory = inv.inventory(raw)
    root_real, ws, mem, roots, creds = plan(raw, inventory, warn)
    stop_msg = stop_runner()
    print(f'runner: {stop_msg or "parado"} (marca runner.stopped gravada: nada religa o runner aqui)')
    work = new_work(f'{paths.NAME}.')
    gpg = Gpg()
    media = {'files': 0, 'bytes': 0}
    state = {}
    try:
        name = free_name(dest)
        local = os.path.join(work, name)

        build = builder(raw, inventory, root_real, ws, mem, roots, creds, handoff, media, state, warn)
        pk = package(gpg, passfile, local, build)
        if media['files']:
            warn.append(f'mídia acima de 20 MB no workspace: {media["files"]} arq., {inv.human(media["bytes"])} (não foi; copie à mão se precisar)')
        man = clear_manifest(inventory, pk.counts, media, state['repos'], handoff, name, 0, '', warn)
        path, size, sha = deliver(local, dest, name, man)
    finally:
        gpg.close()
        shutil.rmtree(work, ignore_errors=True)
    moved = {'when': datetime.now().isoformat(timespec='seconds'), 'from_host': socket.gethostname(), 'file': name,
             'sha256': sha, 'planou': 'não avisado (a troca de computador no Planou vem depois)'}
    os.makedirs(paths.DATA_DIR, exist_ok=True)
    with open(os.path.join(paths.DATA_DIR, 'moved.json'), 'w', encoding='utf-8') as f: json.dump(moved, f, ensure_ascii=False, indent=1)
    L = [f'== EXPORT {paths.NAME}: pacote gravado e conferido (sha256)', f'  {path}  {inv.human(size)}',
         f'  manifesto em claro ao lado: {os.path.basename(path)[:-len(".tar.gz.gpg")]}.json (sem valores nem nomes de arquivo)']
    for label, text in (('instance', 'instância'), ('workspace', 'workspace'), ('memory', 'memória do Claude Code'),
                        ('credentials', 'credenciais de fora da instância'), ('repos', 'patches e commits sem push')):
        c = pk.counts.get(label)
        if c: L.append(f'  {text}: {c["files"]} arq., {inv.human(c["bytes"])}')
    L.append(f'  repositórios: {len(state["repos"])} (com worktrees: {sum(len(r["worktrees"]) for r in state["repos"])}); '
             'vão como remote, branch e commit, mais patch das mudanças sem commit')
    for w in warn: L.append(f'aviso: {w}')
    L += ['', 'Neste computador: o runner ficou parado e a marca runner.stopped segura o religar; data/moved.json anota a saída.',
          'O Planou não foi avisado (a troca de computador no Planou vem nas próximas entregas).',
          f'Para voltar a usar aqui: bash {os.path.join(paths.SCRIPTS, "runner.sh")} {paths.NAME} (ou abra a sessão do agente).',
          f'No outro computador: python3 <skill agent>/scripts/agent.py {paths.NAME} --restore <arquivo> --sem-planou']
    print('\n'.join(L))
    return 0


def cli(rest):
    if '--upload' in rest or '--to-key' in rest:        # PLN1386: the hosted move, sent to Planou (export_upload.py)
        import export_upload
        return export_upload.cli(rest)
    try:
        return export(parse(rest))
    except Fail as e:
        if e.code in (5, 6) and os.path.exists(os.path.join(paths.RUNNER_DIR or '', 'runner.stopped')):
            e = Fail(e.code, f'{e}; o runner ficou parado: bash {os.path.join(paths.SCRIPTS, "runner.sh")} {paths.NAME} liga de novo')
        print(f'export {paths.NAME}: {e}', file=sys.stderr)
        return e.code

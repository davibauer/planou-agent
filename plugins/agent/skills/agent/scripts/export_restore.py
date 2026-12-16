#!/usr/bin/env python3
"""`agent.py <instance> --restore <file> --sem-planou`: brings an instance exported by `--export` (export_pack.py) to
this computer (PLN1214). Without Planou for now: the computer swap in Planou comes in deliveries 4 to 6, so
--sem-planou is required and the "planou" block of the restored config is kept aside (key "_planou_sem_planou").

  agent.py <inst> --restore <file> --sem-planou [--passphrase-file <file>] [--cofre-chave-nova | --sem-cofre] [--bootstrap]

In order:
  1. the passphrase, asked without echo (getpass, handed to gpg through a pipe: never in an argument nor on disk), or
     --passphrase-file (600 or 400, folder 700); an existing instance of the same name with its runner alive stops here;
  2. decrypts and untars into a 0700 folder (umask 077) under ~/.cache/agent-export; a wrong passphrase or a damaged
     package ends with a clear error, the folder removed and nothing else written; a local error writing it (a full
     disk) is exit 13, never a refused package;
  3. never writes over anything: an instance of the same name goes to ~/.config/agent-provisioner/departed/<inst>-<date>
     (the provisioner's folder for employees that left, PLN0205, with its team .session), an existing workspace to
     departed/<inst>-<date>-workspace; a credential or memory already here stays, the package's one goes beside it as
     <path>.restaurado-<date>;
  4. places the instance in ~/.config/agent/<inst>, the workspace, the Claude Code memory (its folder name follows the
     session cwd of this HOME), the credentials, and makes the links again; the origin HOME becomes this HOME in the
     paths, the links and the instance's text files (secrets/ untouched); a /mnt/<drive> path that does not exist here
     goes to the "caminho ausente" list;
  5. clones each repository at the manifest's commit (from the remote, else from the package's bundle of the commits no
     remote had; a repository already here gets the bundle fetched), makes the worktrees (also from a repository that
     was already here), and applies the patch of the uncommitted changes only on a clean tree at that commit; otherwise
     the patch, and the bundle when its commits reached no repository here, stay beside the tree
     (<path>.export-<date>.patch / .bundle) with a warning, worktrees of a repository not restored included;
  6. --sem-planou: the "planou" block goes to "_planou_sem_planou" (the agent runs its sources without Planou);
     the vault of Planou (PLN1280, export_vault.py): secrets/ back to 0700/0600, Planou's address from the package when
     this computer has none (under --receive, the address that command talked to: PLN1416), and the vault key that came is checked against Planou's; when it did not come nothing is
     made nor registered (the output says how to go on); only --cofre-chave-nova registers a new one, and the accesses
     that fell are listed, here and in an alert on Planou; --sem-cofre makes no call to Planou;
  7. touches data/handoff.md when the export had a fresh one (the --load cutoff of 36 h would hide it after a trip),
     writes data/restored.json, runs `agent.py <inst> --validate`, lists the logins to redo with their commands and
     says how to start the runner. It never starts it;
  8. the system packages and environments (PLN1234, export_deps.py): writes data/bootstrap.sh from the package's
     dependency list and runs it in check mode, which shows what this computer already has, what is missing and the
     command that installs each one. Only --bootstrap installs, and only the Python venvs and the node_modules of the
     instance's own folders; a system package (apt, sudo) is never installed here, its command is printed. A missing
     dependency does not change the exit code.

Exit: 0 ok; 2 usage; 4 passphrase file; 5 gpg; 10 wrong passphrase or damaged package; 11 runner of an existing
instance alive; 12 package of another instance or format; 13 restore stopped halfway, or a local error opening the
package such as a full disk (the package is intact).
"""
import errno, getpass, json, os, re, shlex, shutil, signal, subprocess, sys, tarfile, threading, time, zlib
from datetime import datetime

import paths
import export_inventory as inv
import export_vault
import export_deps
import export_pack
from export_pack import Fail, Gpg, check_pass, new_work, sha256, GIT_ENV, FORMAT

ALLOWED = ('export', 'instance', 'workspace', 'memory', 'creds', 'repos')
TEXT_MAX = 5 * 1024 * 1024


def run(*cmd, cwd=None, timeout=900):
    try:
        r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, env={**os.environ, **GIT_ENV})
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, e.__class__.__name__


def git(repo, *args, timeout=900):
    return run('git', '-C', repo, *args, timeout=timeout)


def runner_alive(root):
    try: pid = open(os.path.join(root, 'cache', 'runner', 'runner.pid')).read().strip()
    except OSError: return None
    if not pid.isdigit(): return None
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f: cmd = f.read().split(b'\0')
    except OSError: return None
    return pid if any(c.endswith(b'runner.sh') for c in cmd) else None


# ---------------------------------------------------------------- decrypt

def local_fail(e, where):
    """A local error writing here (a full disk, a folder without permission): exit 13, never a refused package."""
    why = os.strerror(e.errno) if getattr(e, 'errno', None) else e.__class__.__name__
    return Fail(13, f'não consegui gravar o pacote aberto neste computador ({why}, em {where}): '
                    'libere espaço e rode de novo; o pacote continua intacto e nada foi gravado')


DISK_FULL = re.compile(r'No space left on device|Disk quota exceeded', re.I)


def no_space(*dirs):
    """True when any of dirs has no free block left for this user (statvfs; a folder that cannot be asked is not)."""
    for d in dirs:
        try: v = os.statvfs(d)
        except OSError: continue
        if v.f_bavail == 0 or (v.f_files and v.f_favail == 0): return True
    return False


def decrypt(gpg, file, passfile, password, dest):
    """gpg --decrypt | tar (streamed) into dest. Only regular files and folders under the known roots. A refused or
    damaged package is Fail 10; an error writing here (a full disk, a folder without permission) is Fail 13: the
    package is not to blame and nothing is refused. gpg's stderr comes through a pipe (never a file here: a disk
    already full would make a file of its own fail first), read in a thread so a long stderr never blocks gpg. A gpg
    that stops with ENOSPC or EDQUOT in its stderr, or with an empty stderr while the disk of dest or of its home has
    no free block (it could not even make its keybox), is the disk, not the package."""
    args = ['--passphrase-file', passfile] if passfile else None
    r = w = None
    if not args:
        r, w = os.pipe(); args = ['--passphrase-fd', str(r)]
    env = {**os.environ, 'LC_ALL': 'C', 'LANGUAGE': 'C'}       # the messages below are matched in English
    try:
        p = subprocess.Popen(gpg.cmd(*args, '--decrypt', file), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             pass_fds=(r,) if r is not None else (), env=env)
    except OSError as e:
        for fd in (r, w):
            if fd is not None: os.close(fd)
        raise Fail(5, f'não consegui rodar o gpg ({e.__class__.__name__}: {e})') from None
    errs = []
    def drain():
        try:
            for chunk in iter(lambda: p.stderr.read(4096), b''):
                if sum(map(len, errs)) < 1 << 16: errs.append(chunk)
        except (OSError, ValueError): pass
    t = threading.Thread(target=drain, daemon=True); t.start()
    if r is not None:
        os.close(r)
        try: os.write(w, password.encode() + b'\n')
        except OSError: pass
        os.close(w)
    kw = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
    err = write_err = None
    try:
        with tarfile.open(fileobj=p.stdout, mode='r|gz') as tf:
            for m in tf:
                parts = m.name.split('/')
                if (m.name.startswith('/') or '..' in parts or parts[0] not in ALLOWED
                        or not (m.isreg() or m.isdir())):
                    raise tarfile.TarError(f'membro inesperado no pacote: {m.name[:80]}')
                try:
                    tf.extract(m, dest, set_attrs=True, **kw)
                except tarfile.TarError:
                    raise
                except OSError as e:                  # writing here, not reading the package
                    write_err = e
                    break
    except (tarfile.TarError, OSError, EOFError, zlib.error) as e:
        err = e
    try:
        while p.stdout.read(1 << 16): pass
    except OSError: pass
    rc = p.wait()
    t.join(30)
    for f in (p.stdout, p.stderr):
        try: f.close()
        except OSError: pass
    gerr = b''.join(errs).decode('utf-8', 'replace')
    if rc != 0:
        if DISK_FULL.search(gerr):
            m = DISK_FULL.search(gerr).group(0)
            raise local_fail(OSError(errno.EDQUOT if 'quota' in m.lower() else errno.ENOSPC, m), os.path.dirname(dest))
        if re.search(r'bad session key|bad passphrase|decryption failed', gerr, re.I):
            raise Fail(10, 'senha errada: nada foi gravado')
        if write_err: raise local_fail(write_err, os.path.dirname(dest))
        if not gerr.strip() and no_space(dest, gpg.home):
            raise local_fail(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)), os.path.dirname(dest))
        raise Fail(10, f'não consegui decifrar o pacote (gpg saiu com {rc}): nada foi gravado')
    if write_err: raise local_fail(write_err, os.path.dirname(dest))
    if err: raise Fail(10, f'pacote ilegível ({err.__class__.__name__}): nada foi gravado')


# ---------------------------------------------------------------- the restore

class Restore:
    def __init__(self, name, man, staging, stamp, sem_planou=True, move=None):
        self.name, self.man, self.st, self.stamp = name, man, staging, stamp
        self.keep_planou_aside, self.move = sem_planou, move
        self.warn, self.absent, self.notes = [], [], []
        self.a_home, self.b_home = man['home'].rstrip('/') or '/', inv.home()
        self.b_root = os.path.join(paths.wc.agent_base(), name)
        ws = man.get('workspace')
        self.b_ws = self.home_swap(ws['path']) if ws else None
        mem = man.get('memory') or {}
        cc = os.path.expanduser(os.environ.get('CLAUDE_CONFIG_DIR') or '~/.claude')
        self.b_proj = os.path.join(cc, 'projects', inv.slug(self.home_swap(mem['cwd']))) if mem else None
        pairs = [(man['root_real'], self.b_root), (man['root'], self.b_root)]
        if ws: pairs += [(ws['real'], self.b_ws), (ws['path'], self.b_ws)]
        if mem: pairs.append((mem['project'], self.b_proj))
        pairs.append((self.a_home, self.b_home))
        seen, self.pairs = set(), []
        for a, b in sorted(pairs, key=lambda x: -len(x[0] or '')):
            if a and a not in seen: seen.add(a); self.pairs.append((a.rstrip('/'), b))
        self.rx = re.compile('|'.join(re.escape(a) + r'(?=[/\s\'"`,;:)\]}>]|$)' for a, _ in self.pairs))
        self.placed_repos = set()
        self.leftovers = None

    def home_swap(self, p):
        return self.b_home + p[len(self.a_home):] if p == self.a_home or p.startswith(self.a_home + '/') else p

    def map(self, p):
        for a, b in self.pairs:
            if p == a or p.startswith(a + '/'): return b + p[len(a):]
        return p

    def swap_text(self, text):
        d = dict(self.pairs)
        return self.rx.sub(lambda m: d[m.group(0)], text)

    # -------------------------------------------------- helpers

    def drive_missing(self, p):
        """True when p is on a /mnt drive this computer lacks, or on one that did not answer, also through a link
        (inv.resolve never follows a link into a stuck drive). Every check of a path here comes after this one."""
        r = inv.resolve(p)
        if r is None: return True
        m = re.match(r'(/mnt/[a-z])(?:/|$)', r)
        return bool(m) and not os.path.isdir(m.group(1))

    def parent_ok(self, p):
        if self.drive_missing(p): return False
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return True

    def aside(self, p):
        q, n = f'{p}.restaurado-{self.stamp}', 1
        while os.path.lexists(q): n += 1; q = f'{p}.restaurado-{self.stamp}~{n}'
        return q

    def to_leftovers(self, src, label):
        if self.leftovers is None:
            self.leftovers = os.path.join(paths.wc.agent_base() + '-export', 'sobras', f'{self.name}-{self.stamp}')
            os.makedirs(self.leftovers, mode=0o700, exist_ok=True)
        dest = os.path.join(self.leftovers, label)
        shutil.move(src, dest)
        return dest

    def departed(self, path, suffix=''):
        base = os.path.join(os.path.expanduser('~/.config/agent-provisioner/departed'), f'{self.name}-{self.stamp}{suffix}')
        dest, n = base, 1
        while os.path.lexists(dest): dest, n = f'{base}~{n}', n + 1
        os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
        shutil.move(path, dest)
        return dest

    # -------------------------------------------------- steps

    def move_existing_instance(self):
        roots = []
        for r in (self.b_root, paths.ROOT):
            if r and os.path.lexists(r) and r not in roots: roots.append(r)
        for i, r in enumerate(roots):
            dest = self.departed(r, '' if not i else '-antiga')
            sess = os.path.join(os.path.expanduser('~/.config/team'), self.name + '.session')
            if not i and os.path.isfile(sess): shutil.move(sess, os.path.join(dest, self.name + '.session'))
            self.notes.append(f'a instância {self.name} que já existia aqui foi para {inv.show(dest)}')

    def place_root(self, label, target):
        src = os.path.join(self.st, label)
        if not os.path.lexists(src): return False
        if not target or not self.parent_ok(target):
            self.absent.append(f'{label}: {target} (disco não existe aqui; ficou em {inv.show(self.to_leftovers(src, label))})')
            return False
        if os.path.lexists(target):
            if os.path.isdir(target) and not os.path.islink(target) and not os.listdir(target): os.rmdir(target)
            else:
                dest = self.departed(target, f'-{label}')
                self.notes.append(f'o {label} que já existia em {inv.show(target)} foi para {inv.show(dest)}')
        shutil.move(src, target)
        return True

    def place_memory(self):
        mem = self.man.get('memory')
        if not mem or not self.b_proj: return
        target = os.path.join(self.b_proj, 'memory')
        if mem['packed']:
            src = os.path.join(self.st, 'memory')
            if not os.path.lexists(src): return
            os.makedirs(self.b_proj, exist_ok=True)
            if os.path.lexists(target):
                q = self.aside(target); shutil.move(src, q)
                self.warn.append(f'a memória do Claude Code já existia em {inv.show(target)}: a do pacote ficou em {inv.show(q)}')
            else: shutil.move(src, target)
        elif mem.get('link_to'):
            if os.path.lexists(target):
                self.warn.append(f'a memória do Claude Code já existe em {inv.show(target)}: ficou como estava (a do pacote está no workspace)')
            else:
                os.makedirs(self.b_proj, exist_ok=True)
                os.symlink(self.map(mem['link_to']), target)

    def in_unrestored_repo(self, p):
        for r in self.man['repos']:
            b = self.map(r['path'])
            if (p == b or p.startswith(b + '/')) and b not in self.placed_repos: return True
        return False

    def place_creds(self, machine):
        for c in self.man['creds']:
            if bool(c.get('machine')) != machine: continue
            src = os.path.join(self.st, c['arc'])
            if not os.path.lexists(src): continue
            target = self.map(c['path'])
            c['target'] = target
            if self.in_unrestored_repo(target) or self.drive_missing(target):
                self.absent.append(f'credencial {c["why"]}: {target} (ficou em {inv.show(self.to_leftovers(src, c["arc"].replace("/", "-")))})')
                c['target'] = None; continue
            if os.path.lexists(target):
                if os.path.isfile(target) and os.path.isfile(src) and sha256(target) == sha256(src): continue
                q = self.aside(target); shutil.move(src, q); c['target'] = q
                self.warn.append(f'{inv.show(target)} já existe aqui ({c["why"]}): a do pacote ficou em {inv.show(q)}')
                continue
            self.parent_ok(target)
            shutil.move(src, target)

    def _beside(self, path, member, ext):
        """Moves a package member next to path (<path>.export-<date>.<ext>, 0600; its folder made when missing), or to
        the leftovers folder when path is on a drive this computer lacks; returns where it went."""
        src = os.path.join(self.st, member)
        if not self.parent_ok(path):
            return self.to_leftovers(src, f'{os.path.basename(path)}.{ext}')
        q, n = f'{path}.export-{self.stamp}.{ext}', 1
        while os.path.lexists(q): n += 1; q = f'{path}.export-{self.stamp}~{n}.{ext}'
        shutil.move(src, q); os.chmod(q, 0o600)
        return q

    def changes_aside(self, path, e, why, bundle=True):
        """The uncommitted changes (patch) and, unless they already reached a repository here, the commits no remote
        had (bundle) of a tree that could not take them, beside it, with a warning saying how to use them."""
        got = []
        if e.get('patch'):
            got.append(f'as mudanças sem commit ficaram em {inv.show(self._beside(path, e["patch"], "patch"))} (git apply)')
        if bundle and e.get('bundle') and os.path.exists(os.path.join(self.st, e['bundle'])):
            q = self._beside(path, e['bundle'], 'bundle')
            got.append(f'os commits sem push (até {e["commit"][:7]}) ficaram em {inv.show(q)} (git fetch {inv.show(q)} HEAD)')
        self.warn.append(f'{inv.show(path)}: {why}' + (f'; {"; ".join(got)}' if got else ''))

    def has_commit(self, repo, commit, bundle):
        """The commit is in the repository, after fetching the package's bundle when it was not."""
        if git(repo, 'cat-file', '-e', f'{commit}^{{commit}}')[0] == 0: return True
        if bundle:
            git(repo, 'fetch', '-q', os.path.join(self.st, bundle), 'HEAD')
            return git(repo, 'cat-file', '-e', f'{commit}^{{commit}}')[0] == 0
        return False

    def bundle_beside(self, path, e):
        """A copy of the commits no remote had stays beside the tree even when they reached a branch here."""
        if not e.get('bundle') or not os.path.exists(os.path.join(self.st, e['bundle'])): return
        q = self._beside(path, e['bundle'], 'bundle')
        self.notes.append(f'{inv.show(path)}: cópia dos commits sem push em {inv.show(q)} (git fetch {inv.show(q)} HEAD)')

    def _alt_branch(self, repo, name, commit):
        base = f'{name}-restaurado-{self.stamp[:8]}' if name else f'restaurado-{self.stamp[:8]}'
        alt, n = base, 1
        while git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{alt}')[0] == 0:
            if git(repo, 'rev-parse', '-q', f'refs/heads/{alt}^{{commit}}')[1].strip() == commit: return alt
            n += 1; alt = f'{base}-{n}'
        if git(repo, 'branch', alt, commit)[0]: return None
        return alt

    def _advance(self, repo, name, commit, ff):
        """Moves an ancestor branch forward: a fast-forward when it is checked out here (git refuses when it would touch
        a local change), `branch -f` otherwise (git refuses when another tree has it checked out)."""
        if git(repo, 'symbolic-ref', '-q', 'HEAD')[1].strip() == f'refs/heads/{name}':
            return ff and git(repo, 'merge', '-q', '--ff-only', commit)[0] == 0
        return git(repo, 'branch', '-f', name, commit)[0] == 0

    def keep_branch(self, repo, e, where, ff=False):
        """Puts the package's commit on a branch, so no `git gc` prunes the commits that came only in the bundle and no
        local branch is ever moved backwards or sideways. One rule: the branch does not exist, create it at the commit;
        it exists and is an ancestor of the commit, move it forward (fast-forward only when `ff`); else <branch>-restaurado-<AAAAMMDD> (warning). A
        branch checked out in another tree is never moved: it counts as diverged. A detached HEAD gets
        restaurado-<AAAAMMDD>. Returns the branch name, or None when git refused even the new one."""
        name, commit = e.get('branch'), e['commit']
        if not name:
            b = self._alt_branch(repo, None, commit)
            if b: self.notes.append(f'{inv.show(where)}: commits sem push guardados na branch {b} ({commit[:7]})')
            return b
        rc, cur = git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{name}^{{commit}}')
        cur = cur.strip()
        if rc != 0:
            if git(repo, 'branch', name, commit)[0] == 0:
                self.notes.append(f'{inv.show(where)}: branch {name} criada em {commit[:7]}')
                return name
        elif cur == commit:
            return name
        elif (git(repo, 'merge-base', '--is-ancestor', cur, commit)[0] == 0
              and self._advance(repo, name, commit, ff)):
            self.notes.append(f'{inv.show(where)}: branch {name} avançada de {cur[:7]} até {commit[:7]}')
            return name
        alt = self._alt_branch(repo, name, commit)
        if alt:
            self.warn.append(f'{inv.show(where)}: a branch {name} já existe aqui e diverge do pacote (ou está em uso); os '
                             f'commits do pacote ficaram na branch {alt} ({commit[:7]})')
        return alt

    def apply(self, tree, e, bundle_aside=False):
        """Patch onto a tree that is clean and at the manifest's commit; else the changes go beside it. The patch is
        independent of the user's gitconfig (export_pack.repo_state writes it with fixed prefixes and no color)."""
        if not e.get('patch'):
            if bundle_aside and e.get('bundle'): self.changes_aside(tree, e, 'os commits sem push não entraram aqui')
            return
        rc, head = git(tree, 'rev-parse', 'HEAD')
        rc2, st = git(tree, 'status', '--porcelain')
        if rc or rc2 or head.strip() != e['commit'] or st.strip():
            return self.changes_aside(tree, e, f'repositório sujo ou em outro commit (o do pacote é {e["commit"][:7]})',
                                      bundle=bundle_aside)
        p = os.path.join(self.st, e['patch'])
        if (git(tree, '-c', 'apply.whitespace=nowarn', 'apply', '--check', '--binary', p)[0]
                or git(tree, '-c', 'apply.whitespace=nowarn', 'apply', '--binary', p)[0]):
            return self.changes_aside(tree, e, 'o patch não aplicou', bundle=bundle_aside)
        self.notes.append(f'{inv.show(tree)}: mudanças sem commit aplicadas')

    def checkout(self, tree, e):
        """A fresh clone: detach first (the clone's default branch is then free to move), branch by keep_branch."""
        if git(tree, 'checkout', '-q', '--detach', e['commit'])[0]: return False
        if not e.get('branch'): return True
        b = self.keep_branch(tree, e, tree)
        return bool(b) and git(tree, 'checkout', '-q', b)[0] == 0

    def place_repos(self):
        for r in self.man['repos']:
            path = self.map(r['path'])
            placed = self.place_repo(r, path)
            for w in r.get('worktrees') or []:
                if placed: self.place_worktree(path, w)
                else: self.changes_aside(self.map(w['path']), w, 'worktree não refeita (o repositório principal não '
                                         'foi restaurado)')

    def place_repo(self, r, path):
        """The main repository: True when it is usable here afterwards (cloned now or already here)."""
        url = r['urls'].get('origin') or next(iter(r['urls'].values()), None)
        if url and url.startswith('/'): url = self.map(url)
        if self.drive_missing(path):
            self.absent.append(f'repositório: {path}')
            self.changes_aside(path, r, 'disco não existe aqui')
            return False
        if os.path.lexists(path):
            if git(path, 'rev-parse', '--git-dir')[0] != 0:
                self.changes_aside(path, r, 'a pasta já existe e não é repositório; não clonei')
                return False
            self.notes.append(f'{inv.show(path)}: repositório já existia aqui, não clonei')
            self.placed_repos.add(path)
            got = self.has_commit(path, r['commit'], r.get('bundle'))
            if got and r.get('bundle'):
                b = self.keep_branch(path, r, path, ff=True)
                self.notes.append(f'{inv.show(path)}: commits sem push buscados do pacote'
                                  + (f' (branch {b})' if b else ''))
                self.bundle_beside(path, r)
            self.apply(path, r, bundle_aside=not got)
            return True
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rc, out = git(os.path.dirname(path), 'clone', '-q', url, path) if url else (1, 'sem remote')
        if rc and r.get('bundle'):
            shutil.rmtree(path, ignore_errors=True)
            rc, out = git(os.path.dirname(path), 'clone', '-q', os.path.join(self.st, r['bundle']), path)
        if rc:
            shutil.rmtree(path, ignore_errors=True)
            self.changes_aside(path, r, f'não consegui clonar ({out.splitlines()[-1][:160] if out else rc})')
            return False
        self.placed_repos.add(path)
        if not self.has_commit(path, r['commit'], r.get('bundle')) or not self.checkout(path, r):
            self.changes_aside(path, r, f'o commit {r["commit"][:7]} não está no remote nem no pacote')
        else:
            branch = (git(path, 'rev-parse', '--abbrev-ref', 'HEAD')[1] or '').strip()
            self.notes.append(f'{inv.show(path)}: clonado em {branch if branch != "HEAD" else "(solta)"} @ {r["commit"][:7]}')
            self.bundle_beside(path, r)
            self.apply(path, r)
        return True

    def place_worktree(self, repo, w):
        wp = self.map(w['path'])
        if self.drive_missing(wp):
            self.absent.append(f'worktree: {wp}')
            return self.changes_aside(wp, w, 'disco não existe aqui')
        got = self.has_commit(repo, w['commit'], w.get('bundle'))   # the worktrees share the repository's objects
        if os.path.lexists(wp):
            if git(wp, 'rev-parse', '--git-dir')[0] == 0:
                if got and w.get('bundle'):
                    self.keep_branch(repo, w, wp)
                    self.bundle_beside(wp, w)
                return self.apply(wp, w, bundle_aside=not got)
            return self.changes_aside(wp, w, 'a pasta já existe e não é worktree')
        if not got:
            return self.changes_aside(wp, w, f'worktree não refeita (o commit {w["commit"][:7]} não está aqui)')
        os.makedirs(os.path.dirname(wp), exist_ok=True)
        rc = 1
        if w.get('branch'):
            b = self.keep_branch(repo, w, wp)
            if b: rc, _ = git(repo, 'worktree', 'add', '-q', wp, b)
            if rc and b and b == w['branch']:              # the branch is checked out in another tree
                b = self._alt_branch(repo, b, w['commit'])
                if b:
                    rc, _ = git(repo, 'worktree', 'add', '-q', wp, b)
                    if not rc: self.warn.append(f'{inv.show(wp)}: a branch {w["branch"]} está em uso em outra pasta; '
                                                f'a worktree ficou na branch {b}')
        else:
            b = self.keep_branch(repo, w, wp)               # a detached worktree: the commit still gets a branch
        if rc: rc, _ = git(repo, 'worktree', 'add', '-q', '--detach', wp, w['commit'])
        if rc: return self.changes_aside(wp, w, 'worktree não refeita (git worktree add falhou)')
        self.bundle_beside(wp, w)
        self.apply(wp, w)

    def root_dir(self, arc):
        if arc == 'instance': return self.b_root
        if arc == 'workspace': return self.b_ws
        if arc == 'memory': return os.path.join(self.b_proj, 'memory') if self.b_proj else None
        for c in self.man['creds']:
            if c['arc'] == arc: return c.get('target')
        return None

    def make_links(self):
        for l in self.man['links']:
            base = self.root_dir(l['root'])
            if not base or not os.path.isdir(base): continue
            rel = l.get('rel') or ''
            if rel.startswith('/') or '..' in rel.split('/'):
                self.warn.append(f'link recusado no pacote ({rel[:80]}): fora da pasta dele'); continue
            link = os.path.join(base, rel)
            if os.path.lexists(link): continue
            target = self.map(l['target']) if l['target'].startswith('/') else l['target']
            os.makedirs(os.path.dirname(link), exist_ok=True)
            os.symlink(target, link)
            full = target if target.startswith('/') else os.path.join(os.path.dirname(link), target)
            if self.drive_missing(full) or not inv.s_exists(full):
                self.absent.append(f'link {inv.show(link)} -> {target}')

    def text_files(self):
        """The instance's text files (config, data, adapters, behaviors; never secrets/ nor cache/), following the
        config/ link into the workspace."""
        tops = [self.b_root]
        conf = os.path.join(self.b_root, 'config')
        if os.path.islink(conf) and inv.s_isdir(conf): tops.append(inv.resolve(conf))
        for top in tops:
            stack = ['']
            while stack:
                rel = stack.pop()
                try: entries = list(os.scandir(os.path.join(top, rel)))
                except OSError: continue
                for e in entries:
                    r = os.path.join(rel, e.name) if rel else e.name
                    if top == self.b_root and r in ('secrets', 'cache'): continue
                    if e.is_dir(follow_symlinks=False): stack.append(r)
                    elif e.is_file(follow_symlinks=False): yield e.path

    def swap_texts(self):
        n = 0
        for p in self.text_files():
            try:
                if os.path.getsize(p) > TEXT_MAX: continue
                with open(p, 'rb') as f: data = f.read()
                if b'\0' in data[:8192]: continue
                text = data.decode('utf-8')
            except (OSError, UnicodeDecodeError): continue
            new = self.swap_text(text)
            if new == text: continue
            mode = os.stat(p).st_mode & 0o7777
            tmp = p + f'.restore-{os.getpid()}'
            with open(tmp, 'w', encoding='utf-8') as f: f.write(new)
            os.chmod(tmp, mode); os.replace(tmp, p)
            n += 1
        if n: self.notes.append(f'HOME de origem trocado por {self.b_home} em {n} arquivo(s) da instância')

    def config_path(self):
        for p in (os.path.join(self.b_root, 'config', 'config.json'), os.path.join(self.b_root, 'config.json')):
            if os.path.isfile(p): return p
        return None

    def absent_in_config(self):
        p = self.config_path()
        try:
            with open(p, encoding='utf-8') as f: cfg = json.load(f)
        except (OSError, ValueError, TypeError): return
        rx = re.compile(r'/mnt/[a-z](?=/)[^\s\'"`),;\]}>]*')
        for key, val in inv.strings(cfg):
            for m in rx.finditer(val):
                q = m.group(0).rstrip('.:')
                if self.drive_missing(q) or not os.path.lexists(q): self.absent.append(f'config.json {key}: {q}')

    def sem_planou(self):
        p = self.config_path()
        try:
            with open(p, encoding='utf-8') as f: cfg = json.load(f)
        except (OSError, ValueError, TypeError):
            self.warn.append('config.json ilegível: não consegui desligar o bloco planou'); return
        if 'planou' not in cfg:
            self.notes.append('sem bloco planou no config: nada a desligar'); return
        cfg['_planou_sem_planou'] = cfg.pop('planou')
        tmp = p + f'.restore-{os.getpid()}'
        with open(tmp, 'w', encoding='utf-8') as f: json.dump(cfg, f, ensure_ascii=False, indent=2); f.write('\n')
        os.chmod(tmp, os.stat(p).st_mode & 0o7777); os.replace(tmp, p)
        self.notes.append('--sem-planou: o bloco "planou" do config foi guardado em "_planou_sem_planou"; o agente roda as '
                          'fontes sem o Planou (sem fila, conversa e heartbeat). Para religar à mão, renomeie a chave de '
                          'volta para "planou" (a troca de computador no Planou vem nas próximas entregas)')

    def finish(self, file):
        h = os.path.join(self.b_root, 'data', 'handoff.md')
        if (self.man.get('handoff') or {}).get('fresh') and os.path.isfile(h):
            os.utime(h)                         # the export's handoff counts as fresh here, however long the trip
            self.notes.append('a passagem do export (data/handoff.md) vale como nova: aparece no --load')
        os.makedirs(os.path.join(self.b_root, 'data'), exist_ok=True)
        with open(os.path.join(self.b_root, 'data', 'restored.json'), 'w', encoding='utf-8') as f:
            done = {'when': datetime.now().isoformat(timespec='seconds'), 'from_host': self.man.get('host'),
                    'exported': self.man.get('created'), 'file': os.path.basename(file), 'sem_planou': self.keep_planou_aside}
            if self.move:                       # --receive (PLN1381): the same command again goes on from here
                done.update(self.move)
                done['logins'] = [{'what': e.get('what'), 'how': e.get('how')}
                                  for e in self.man.get('login_again') or [] if isinstance(e, dict)]
            json.dump(done, f, ensure_ascii=False, indent=1)

    def go(self, file):
        self.move_existing_instance()
        os.makedirs(os.path.dirname(self.b_root), exist_ok=True)
        shutil.move(os.path.join(self.st, 'instance'), self.b_root)
        n = export_vault.secure(self.b_root)    # now, before the clones: a failure in a later step must not leave the package's modes
        if n: self.notes.append(f'permissões de secrets/ corrigidas ({n}): pasta 0700, arquivos 0600')
        if self.b_ws: self.place_root('workspace', self.b_ws)
        self.place_memory()
        self.place_creds(machine=True)
        self.place_repos()
        self.place_creds(machine=False)
        self.make_links()
        self.swap_texts()
        self.absent_in_config()
        if self.keep_planou_aside: self.sem_planou()
        self.finish(file)


BOOTSTRAP_S, BOOTSTRAP_CHECK_S = 3600, 120


def bootstrap_run(cmd, limit):
    """(output, ran out of time). The script runs in a process group of its own: when the time ends the whole group is
    killed (a pip or an npm still writing would race the person running the script by hand) and what it had already
    printed is kept."""
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                             errors='replace', start_new_session=True, env={**os.environ, **GIT_ENV})
    except OSError as e:
        return e.__class__.__name__, False

    def kill():
        try: os.killpg(p.pid, signal.SIGKILL)
        except OSError: pass

    try:
        return (p.communicate(timeout=limit)[0] or '').strip(), False
    except subprocess.TimeoutExpired:
        kill()
        try: out = p.communicate(timeout=10)[0]
        except (subprocess.SubprocessError, OSError, ValueError): out = ''
        return (out or '').strip(), True
    except BaseException:                       # Ctrl-C at the restore: the group is not the terminal's, so it would
        kill()                                  # go on installing alone
        raise


def bootstrap_lines(rs, man, install):
    """Writes data/bootstrap.sh (and the venvs' requirements in data/bootstrap/) from the package's dependency list and
    runs it: without --bootstrap it only checks; with it, it also makes the venvs and the instance's node_modules
    again. Never a system package: the script only prints those commands (export_deps.bootstrap). A missing
    dependency never fails the restore."""
    deps = man.get('deps')
    if not isinstance(deps, dict):
        return ['-- programas e ambientes: o pacote não traz a lista (export de uma versão anterior); na origem, '
                f'agent.py {rs.name} --export --dry mostra o que o agente usa']
    data = os.path.join(rs.b_root, 'data')
    script, req_dir = os.path.join(data, 'bootstrap.sh'), os.path.join(data, 'bootstrap')
    try:
        text, files = export_deps.bootstrap(deps, man.get('login_again'), rs.name,
                                            datetime.now().strftime('%d/%m/%Y %H:%M'), rs.map, req_dir)
        if files: os.makedirs(req_dir, exist_ok=True)
        for n, body in files.items():
            with open(os.path.join(req_dir, n), 'w', encoding='utf-8') as f: f.write(body)
        with open(script, 'w', encoding='utf-8') as f: f.write(text)
        os.chmod(script, 0o700)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        return [f'aviso: não consegui gravar o bootstrap ({e.__class__.__name__}); confira os programas à mão']
    L = [f'-- programas e ambientes deste computador ({inv.show(script)}'
         + (', com --bootstrap: venvs e node_modules da instância recriados)' if install else ', só conferência)')]
    limit = BOOTSTRAP_S if install else BOOTSTRAP_CHECK_S
    if install:                                 # its output only comes at the end, and a pip may take long
        print(f'bootstrap: recriando os venvs e os node_modules da instância; pode levar até {limit // 60 or 1} min e o '
              'resultado aparece no fim', file=sys.stderr, flush=True)
    out, timed_out = bootstrap_run(['bash', script, '--sem-logins'] + (['--install'] if install else []), limit)
    L += [f'  {x}' for x in out.splitlines() if x.strip()]
    if timed_out:
        L.append(f'  aviso: o bootstrap passou de {limit // 60 or 1} min e foi interrompido. O script ficou gravado: rode à '
                 f'mão, quantas vezes precisar: bash {shlex.quote(script)}' + (' --install' if install else ''))
    return L


def parse(rest):
    opts = {'file': None, 'passfile': None, 'sem_planou': False, 'vault': 'auto', 'bootstrap': False}
    i, asked = 0, set()
    while i < len(rest):
        a = rest[i]
        if a in ('--restore', '--passphrase-file') and i + 1 < len(rest):
            opts['file' if a == '--restore' else 'passfile'] = os.path.abspath(os.path.expanduser(rest[i + 1])); i += 2; continue
        if a == '--sem-planou': opts['sem_planou'] = True; i += 1; continue
        if a == '--bootstrap': opts['bootstrap'] = True; i += 1; continue
        if a in ('--cofre-chave-nova', '--sem-cofre'):         # PLN1280 (export_vault.py)
            opts['vault'] = 'new' if a == '--cofre-chave-nova' else 'off'; asked.add(a); i += 1; continue
        raise Fail(2, f'uso: agent.py {paths.NAME} --restore <arquivo> --sem-planou [--passphrase-file <arquivo>] [--cofre-chave-nova | --sem-cofre] [--bootstrap]; '
                      f'argumento desconhecido: {a}')
    if len(asked) > 1:
        raise Fail(2, '--cofre-chave-nova e --sem-cofre não andam juntas: a primeira registra uma chave nova no Planou, a '
                      'segunda não chama o Planou; escolha uma')
    if not opts['file']: raise Fail(2, f'uso: agent.py {paths.NAME} --restore <arquivo> --sem-planou')
    if not opts['sem_planou']:
        raise Fail(2, 'por enquanto só existe --restore <arquivo> --sem-planou (a troca de computador no Planou vem nas '
                      'próximas entregas)')
    return opts


def check_runner(name):
    for r in {os.path.join(paths.wc.agent_base(), name), *([paths.ROOT] if paths.NAME == name else [])}:
        pid = runner_alive(r)
        if pid: raise Fail(11, f'a instância {name} já existe aqui com o runner ligado (pid {pid}); pare antes: '
                               f'bash {os.path.join(paths.SCRIPTS, "runner.sh")} {name} stop')


def restore(opts, password=None):
    """The restore of a package. password: the passphrase already in memory (the hosted move, export_receive.py: the
    passphrase of K, never on disk); otherwise --passphrase-file or the terminal. opts['name'] None: the instance's name
    comes from the package (checked against the instance name rules). opts['move']: {move_id, move_code} written in
    data/restored.json, with the package's list of logins. opts['logins'] False: the caller asks for the logins itself (one by one)."""
    name, file = opts.get('name', paths.NAME), opts['file']
    inv.probe_drives()                          # the package may sit on a drive (the Drive): never hang on it
    if inv.resolve(file) is None: raise Fail(2, f'o disco do pacote não respondeu: {file}')
    if not inv.s_isfile(file): raise Fail(2, f'pacote não encontrado: {file}')
    if not shutil.which('gpg'): raise Fail(5, 'gpg não instalado (sudo apt install gnupg)')
    if name: check_runner(name)
    if password is not None:
        if not password: raise Fail(4, 'senha vazia')
    elif opts['passfile']: check_pass(opts['passfile'])
    else:
        try: password = getpass.getpass('senha do pacote (a da cópia diária): ')
        except (EOFError, OSError): raise Fail(4, 'sem terminal para pedir a senha: use --passphrase-file <arquivo>')
        if not password: raise Fail(4, 'senha vazia')
    os.umask(0o077)
    stamp = datetime.now().strftime('%Y%m%d%H%M%S')
    try: staging = new_work(f'restore-{name or "pacote"}.')
    except OSError as e: raise local_fail(e, inv.show(export_pack.work_base())) from None
    try: gpg = Gpg()
    except OSError as e:
        shutil.rmtree(staging, ignore_errors=True)     # its own empty folder, just made
        raise local_fail(e, inv.show(export_pack.work_base())) from None
    try:
        decrypt(gpg, file, None if password is not None else opts['passfile'], password, staging)
        password = None
        try:
            with open(os.path.join(staging, 'export', 'manifest.json'), encoding='utf-8') as f: man = json.load(f)
        except (OSError, ValueError): raise Fail(12, 'pacote sem manifesto: não é um export do agent')
        if not isinstance(man, dict) or man.get('kind') != 'agent-export' or man.get('format') != FORMAT:
            raise Fail(12, f'formato do pacote desconhecido ({man.get("kind") if isinstance(man, dict) else None})')
        if not name:
            name = man.get('instance')
            if not isinstance(name, str) or not paths.valid_name(name):
                raise Fail(12, 'o pacote não traz um nome de instância válido')
            paths.instance(name)
            check_runner(name)
        if man.get('instance') != name:
            raise Fail(12, f'o pacote é da instância {man.get("instance")}, não de {name}')
        rs = Restore(name, man, staging, stamp, sem_planou=opts['sem_planou'], move=opts.get('move'))
        try: rs.go(file)
        except (OSError, shutil.Error, subprocess.SubprocessError) as e:
            raise Fail(13, f'restore incompleto ({e.__class__.__name__}: {e}); o pacote continua intacto: rode de novo '
                           '(o que já foi gravado vai para departed/)')
    finally:
        gpg.close()
        shutil.rmtree(staging, ignore_errors=True)
    L = [f'== RESTORE {name}: instância em {inv.show(rs.b_root)} (do pacote de {man.get("created")}, computador {man.get("host")})']
    if rs.b_ws: L.append(f'  workspace: {inv.show(rs.b_ws)}')
    L += [f'  {n}' for n in rs.notes]
    for w in rs.warn: L.append(f'aviso: {w}')
    if rs.absent:
        L.append('caminho ausente (não existe neste computador; ajuste o config ou crie):')
        L += [f'  {a}' for a in rs.absent]
    L.append('')
    L += export_vault.restore_step(name, rs.b_root, man, opts['vault'], lambda p: rs.departed(p, '-cofre.key'),
                                   base=opts.get('base_url'))
    L.append('')
    L.append(f'-- agent.py {name} --validate')
    rc, out = run(sys.executable, os.path.join(paths.SCRIPTS, 'agent.py'), name, '--validate', timeout=300)
    L += [f'  {x}' for x in (out.splitlines() or ['ok'])]
    if rc: L.append(f'  (saiu com {rc}: corrija antes de ligar o runner)')
    L.append('')
    L += bootstrap_lines(rs, man, opts['bootstrap'])
    if opts.get('logins', True):
        L.append('')
        L.append('-- precisa login de novo neste computador:')
        for e in man.get('login_again') or []: L.append(f'  {e["what"]}: {e["how"]}')
    if not opts.get('move'):                    # --receive says it only once Planou took the restore (PLN1381)
        L += [''] + start_lines(name)
    print('\n'.join(L), flush=True)
    return man


def start_lines(name):
    """How to turn the restored instance's runner on (never turned on by the restore itself)."""
    return [f'O runner NÃO foi ligado. Para ligar: abra a sessão do agente (team {name}) e carregue /agent {name}, '
            f'que liga o runner; ou à mão: bash {os.path.join(paths.SCRIPTS, "runner.sh")} {name}',
            f'Teste uma fonte antes: python3 {os.path.join(paths.SCRIPTS, "agent.py")} {name} --dry --so <fonte>']


def cli(rest):
    try:
        restore(parse(rest))
        return 0
    except Fail as e:
        print(f'restore {paths.NAME}: {e}', file=sys.stderr)
        return e.code

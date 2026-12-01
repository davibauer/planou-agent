#!/usr/bin/env python3
"""PreToolUse hook of the agent plugin (PLN1253): no session and no subagent (the worker included) reads, copies or
rewrites the private key of the credential vault, <instance>/secrets/cofre.key. Only `cofre` (scripts/cofre.py) opens
it, as a process of its own, and nothing of it ever reaches the model.

Denied (permissionDecision "deny", with the reason):
  - Read, Edit, Write, MultiEdit, NotebookEdit of a cofre.key (the path resolved: relative to the cwd, ~, links) in a
    folder named secrets;
  - Grep whose path is that file or the secrets folder holding it (a search higher up skips the file: it starts with a
    NUL, so grep and ripgrep treat it as binary);
  - Bash, read word by word (`;`, `&&`, `|` and parentheses apart from the words), with the variables assigned in the
    same command and the environment's expanded (an unknown one counts as `*`), braces expanded ({cofre,x}.key) and
    a `cd X` in the command taken as the folder of the words after it, whose command:
      names the key file (a path into a secrets folder, or cofre.key with a secrets folder in the same command);
      has a word that resolves to it, or a glob (secrets/*, `cd .../secrets && cat *`, c*) that matches it;
      hands a tool that copies, packs or dumps bytes (cp, tar, rsync, zip, base64, xxd...) a folder holding a key:
      the secrets folder, the instance, or any folder of ~/.config above a key (tar of ~/.config/agent or of ~/.config
      itself; never the home folder above it).
    Code that only mentions the name (grep -rn cofre.key src/) passes.

The direct forms only: an interpreter (python3 -c "open(...)"), a script, a command built at run time or one that
lists the folder and copies by name passes. Best effort against a mistake or an injected instruction, not against
someone at the keyboard: the boundary of the same Linux user is phase 4 of the design (one user per employee). Any
error: exit 0 and no output (a broken hook must never stop a session).

How it loads: the `team` launcher (team.sh) passes it with --settings next to the Stop hook (the skills are linked, not
installed as a plugin); the plugin's hooks/hooks.json covers a plugin install. Both running is harmless.
"""
import fnmatch, glob, json, os, re, shlex, sys

KEY_RE = re.compile(r'^\.?cofre\.key(\..*)?$')
DUMPERS = {'cp', 'scp', 'rsync', 'tar', 'bsdtar', 'cpio', 'pax', 'zip', '7z', '7za', 'gzip', 'bzip2', 'xz', 'zstd', 'lz4',
           'base64', 'base32', 'basenc', 'xxd', 'od', 'hexdump', 'strings', 'dd', 'install', 'ln', 'mv', 'rclone', 'unison'}
OPERATOR = re.compile(r'^[();<>|&]+$')
ASSIGN = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', re.S)
VAR = re.compile(r'\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))')
BRACES = re.compile(r'\{([^{}]*,[^{}]*)\}')
REASON = ('a chave privada do cofre (secrets/cofre.key) nunca passa pelo modelo nem e copiada: so o comando `cofre` a '
          'abre. Para usar uma credencial: cofre run --env NOME=<credencial> -- <comando>.')


def resolve(path, cwd):
    p = os.path.expanduser(str(path))
    if not os.path.isabs(p): p = os.path.join(cwd or os.getcwd(), p)
    return os.path.realpath(p)


def is_key(path):
    return bool(KEY_RE.match(os.path.basename(path))) and os.path.basename(os.path.dirname(path)) == 'secrets'


def config_home():
    """~/.config, where every instance lives (watch_core.config: ~/.config/agent/<name>, or a legacy ~/.config/<name>)."""
    return os.path.realpath(os.path.expanduser('~/.config'))


def known_keys():
    home = config_home()
    found = set()
    for pattern in ('agent/*/secrets/cofre.key', 'work-watch/*/secrets/cofre.key', '*/secrets/cofre.key'):
        found.update(os.path.realpath(p) for p in glob.glob(os.path.join(home, pattern)))
    return found


def holds_key(path, keys=None):
    """A folder with a cofre.key in it or below it: the secrets folder, an instance (secrets/cofre.key), or any folder
    of ~/.config above a known key (the folder of the instances, ~/.config itself). Never above ~/.config, nor a folder
    elsewhere with instances deeper down: `cp x .` in the home folder or `cp x /tmp` is not a copy of the key."""
    try:
        if not os.path.isdir(path): return False
        if os.path.basename(path) == 'secrets' and os.path.exists(os.path.join(path, 'cofre.key')): return True
        if os.path.exists(os.path.join(path, 'secrets', 'cofre.key')): return True
        real, home = os.path.realpath(path), config_home()
        if real != home and not real.startswith(home + os.sep): return False
        return any(k.startswith(real + os.sep) for k in (known_keys() if keys is None else keys))
    except (OSError, ValueError):
        return False


def words(cmd):
    """The words of a shell command, with the operators (; && | ( ) < >) apart even when glued to a word."""
    try:
        lx = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lx.whitespace_split, lx.commenters = True, ''
        return list(lx)
    except ValueError:
        return [t for t in re.split(r'[\s;&|()<>]+', cmd) if t]


def expand(word, variables):
    """$X and ${X} from the command's own assignments, then the environment; unknown: `*` (a glob)."""
    def sub(m):
        name = m.group(1) or m.group(2)
        v = variables.get(name, os.environ.get(name))
        return '*' if v is None else v
    return VAR.sub(sub, word)


def braces(word, limit=64):
    m = BRACES.search(word)
    if not m: return [word]
    out = []
    for alt in m.group(1).split(','):
        out += braces(word[:m.start()] + alt + word[m.end():], limit)
        if len(out) >= limit: break
    return out[:limit]


def globbed(part, cwd):
    p = os.path.expanduser(part)
    if not os.path.isabs(p): p = os.path.join(cwd, p)
    try: return glob.glob(p)[:500]
    except (OSError, ValueError, re.error): return []


def bash_denied(cmd, cwd):
    """See the module's docstring. Naming cofre.key alone (grep -rn cofre.key src/) is not denied: code that mentions
    the file is not the file."""
    toks = words(cmd)
    cwd = cwd or os.getcwd()
    dumps = any(os.path.basename(t) in DUMPERS for t in toks if not OPERATOR.match(t))
    keys = known_keys() if dumps else ()
    variables, names_key, secrets_named = {}, False, False
    for i, tok in enumerate(toks):
        if OPERATOR.match(tok): continue
        m = ASSIGN.match(tok)
        if m: variables[m.group(1)] = expand(m.group(2), variables)
        for word in braces(expand(tok, variables)):
            for part in [word] + [p for p in re.split(r'[=:]', word) if p and p != word]:
                base = os.path.basename(part.rstrip('/'))
                if KEY_RE.match(base):
                    names_key = True
                    if 'secrets/' in part or is_key(resolve(part, cwd)): return True
                if base == 'secrets': secrets_named = True
                if any(c in part for c in '*?['):
                    if any(is_key(os.path.realpath(g)) for g in globbed(part, cwd)): return True
                    if '/' in part:
                        folder, pattern = part.rsplit('/', 1)
                        if folder.rstrip('/').endswith('secrets') and fnmatch.fnmatch('cofre.key', pattern or '*'): return True
                elif dumps and holds_key(resolve(part, cwd), keys):
                    return True                          # cp -r <instance> /tmp, tar of ~/.config/agent
        if tok in ('cd', 'pushd') and i + 1 < len(toks) and not OPERATOR.match(toks[i + 1]):
            cwd = resolve(expand(toks[i + 1], variables), cwd)   # the words after it are relative to that folder
    return names_key and secrets_named


def decide(event):
    tool, inp, cwd = event.get('tool_name') or '', event.get('tool_input') or {}, event.get('cwd') or ''
    if not isinstance(inp, dict): return False
    if tool in ('Read', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
        p = inp.get('file_path') or inp.get('notebook_path')
        return bool(p) and is_key(resolve(p, cwd))
    if tool == 'Grep':
        p = inp.get('path')
        if not p: return False
        r = resolve(p, cwd)
        return is_key(r) or (os.path.basename(r) == 'secrets' and holds_key(r))
    if tool == 'Bash':
        cmd = inp.get('command')
        return isinstance(cmd, str) and bash_denied(cmd, cwd)
    return False


def main():
    try:
        event = json.loads(sys.stdin.read() or '{}')
        if not isinstance(event, dict) or not decide(event): return 0
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                                 'permissionDecisionReason': REASON}}, ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())

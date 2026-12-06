#!/usr/bin/env python3
"""Keeps a Slack browser session alive for a work-inbox profile, so slack_pull.py does not depend on pasted cookies.

Why: some workspaces (SSO, endpoint protection) answer HTTP 403 with an empty body to every Web API call that carries
only the `d` cookie. They also want `dbd`, a short-lived cookie (about 30 minutes) signed for the egress IP of the
machine, and only a browser with the session open gets a new one. A pasted cookie therefore dies within the half hour.

How: the profile gets its own Chromium profile folder (Playwright, `profiles/<profile>/slack-browser/`, 0700). The user
signs in there once (`--login`, a visible window). From then on a refresh opens Slack in that same browser, hidden,
lets Slack renew its cookies, and copies the cookies and the current `xoxc-` token into the profile's config.json.
slack_pull.py asks for a refresh by itself when `dbd` is about to expire or the API answers 403 / invalid_auth.

  slack_session.py --profile acme --login     # once: a window opens, sign in; it closes by itself and reopens hidden as a check
  slack_session.py --profile acme             # refresh now (hidden browser, about 10-20 s)
  slack_session.py --profile acme --if-due    # refresh only when dbd expires in less than 5 minutes
  slack_session.py --profile acme --status    # what is saved: last 4 characters and the dbd expiry, never the values

Exit codes: 0 ok, 3 the session needs a new sign-in (--login), 4 any other failure, 75 not enough free memory.
Nothing here prints a token or a cookie value. Playwright is imported only when a browser is really needed.

Memory: the browser runs in a user scope with a ceiling (`systemd-run --user --scope -p MemoryMax=3G
-p MemorySwapMax=0`, when systemd-run is there) and does not start with less than WORK_INBOX_SLACK_MIN_AVAIL_MB free
(default 6144, or a third of the RAM on a smaller machine).
"""
import argparse, fcntl, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inbox_paths

BROWSER_DIR = 'slack-browser'          # Chromium profile folder inside the work-inbox profile
LOCK = 'slack-session.lock'
FAIL = 'slack-session.fail'            # last failed refresh: {"at": epoch, "code": n, "msg": "..."}
DUE_S = 300                            # refresh when dbd has less than this left
FAIL_BACKOFF_S = 600                   # a refresh that asked for a sign-in is not tried again for this long
RECENT_S = 60                          # a refresh done this recently by another process is reused
REFRESH_TIMEOUT_S = 90
EXIT_LOGIN, EXIT_FAIL, EXIT_MEM = 3, 4, 75
# analytics and consent cookies: never needed by the API
SKIP_COOKIES = re.compile(r'^(Optanon|utm|_ga|_gcl|_gid|_fbp|__|PageCount|existing_users_hp)', re.I)
DBD = re.compile(r'^v\d+-signed-(\d{9,11})-')
FALLBACK_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
               'Chrome/158.0.0.0 Safari/537.36')


# ---------- pure helpers (slack_pull.py imports these; no browser) ----------
def profile_dir(profile):
    return os.path.join(inbox_paths.base(), 'profiles', profile)


def load(pdir):
    with open(os.path.join(pdir, 'config.json')) as f: return json.load(f)


def save(pdir, cfg):
    """Atomic and 0600: a tick may be reading the file while it is rewritten."""
    path = os.path.join(pdir, 'config.json')
    tmp = f'{path}.{os.getpid()}.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f: json.dump(cfg, f, indent=1)
    os.replace(tmp, path)


def dbd_expiry(cfg):
    """Epoch at which the saved dbd stops working, or None when the profile has no dbd."""
    v = (cfg.get('slack_cookies') or {}).get('dbd')
    if not v: return None
    m = DBD.match(urllib.parse.unquote(v))
    if m: return int(m.group(1))
    return int(cfg['slack_dbd_exp']) if cfg.get('slack_dbd_exp') else None


def due(cfg, now=None):
    exp = dbd_expiry(cfg)
    return exp is not None and exp - (now or time.time()) < DUE_S


def _safe(name, value):
    return bool(re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+", name or '')) and bool(value) \
        and not re.search(r'[\s;,"\\\x00-\x1f\x7f]', value)


def cookie_header(d, extras=None):
    """`d` first (percent-encoded, as the browser sends it), then the extra cookies of the session (dbd, d-s, x...)."""
    parts = []
    if d: parts.append('d=' + (d if '%' in d else urllib.parse.quote(d, safe='')))
    for k, v in (extras or {}).items():
        if k != 'd' and _safe(k, v): parts.append(f'{k}={v}')
    return '; '.join(parts)


def parse_cookie_arg(text):
    """--cookie accepts the bare xoxd value, `d=xoxd-...` or a whole Cookie header: (d, {the other cookies})."""
    text = re.sub(r'^\s*cookie:\s*', '', (text or '').strip(), flags=re.I)
    if '=' not in text.split(';')[0] or text.startswith('xoxd-'): return text, {}
    d, extras = None, {}
    for part in text.split(';'):
        k, _, v = part.strip().partition('=')
        if k == 'd': d = v
        elif _safe(k, v) and not SKIP_COOKIES.match(k): extras[k] = v
    return d, extras


def has_session(pdir):
    return os.path.isdir(os.path.join(pdir, BROWSER_DIR))


def tail(s, n=4):
    return ('…' + s[-n:]) if s else '-'


def when(epoch):
    if not epoch: return '-'
    left = int(epoch - time.time())
    txt = datetime.fromtimestamp(epoch).strftime('%d/%m %H:%M:%S')
    return f'{txt} ({"em" if left >= 0 else "ha"} {abs(left) // 60} min)'


def _read_fail(pdir):
    try:
        with open(os.path.join(pdir, FAIL)) as f: return json.load(f)
    except (OSError, ValueError): return None


def _write_fail(pdir, code, msg):
    path = os.path.join(pdir, FAIL)
    if code == 0:
        try: os.remove(path)
        except OSError: pass
        return
    with open(path, 'w') as f: json.dump({'at': int(time.time()), 'code': code, 'msg': msg}, f)
    os.chmod(path, 0o600)


def login_hint(profile):
    return f'entrar de novo com: python3 {os.path.abspath(__file__)} --profile {profile} --login'


def renew(profile, pdir=None, run=subprocess.run):
    """What slack_pull.py calls: one refresh in a separate process (the browser never loads in the caller).

    (True, '') when config.json now holds a fresh session; (False, why) otherwise. Without a saved browser session it
    does nothing. A refresh that asked for a sign-in is not repeated for FAIL_BACKOFF_S: every tick would open a
    browser just to hear the same answer.
    """
    pdir = pdir or profile_dir(profile)
    if not has_session(pdir):
        return False, 'perfil sem sessao de navegador do Slack; ' + login_hint(profile)
    f = _read_fail(pdir)
    if f and f.get('code') == EXIT_LOGIN and time.time() - f.get('at', 0) < FAIL_BACKOFF_S:
        return False, f.get('msg') or 'a sessao do navegador do Slack venceu; ' + login_hint(profile)
    try:
        r = run([sys.executable, os.path.abspath(__file__), '--profile', profile], capture_output=True, text=True,
                timeout=REFRESH_TIMEOUT_S + 30)
    except subprocess.TimeoutExpired:
        return False, 'a renovacao da sessao do Slack passou do tempo'
    if r.returncode == 0: return True, ''
    lines = [x for x in (r.stderr or r.stdout or '').strip().splitlines() if x.strip()]
    return False, (lines[-1] if lines else f'a renovacao da sessao do Slack falhou (exit {r.returncode})')


# ---------- memory ----------
def _meminfo(key, proc='/proc'):
    try:
        with open(os.path.join(proc, 'meminfo')) as f:
            for line in f:
                if line.startswith(key + ':'): return int(line.split()[1]) // 1024
    except (OSError, ValueError): pass
    return None


def memory_ok(proc='/proc'):
    """(ok, text). Default floor: 6 GB free, or a third of the RAM on a machine too small for that."""
    avail, total = _meminfo('MemAvailable', proc), _meminfo('MemTotal', proc)
    if avail is None: return True, ''
    floor = os.environ.get('WORK_INBOX_SLACK_MIN_AVAIL_MB')
    floor = int(floor) if floor else min(6144, (total or 18432) // 3)
    return avail >= floor, f'memoria livre {avail} MB, minimo {floor} MB'


def _scoped(argv):
    """Re-runs this script under a memory ceiling, once. Without systemd-run (or a user manager) it just goes on."""
    if os.environ.get('WORK_INBOX_SLACK_SCOPED') or os.environ.get('WORK_INBOX_SLACK_NO_SCOPE'): return
    sr = shutil.which('systemd-run')
    if not sr: return
    cap = ['--user', '--scope', '-q', '-p', 'MemoryMax=' + os.environ.get('WORK_INBOX_SLACK_MEMORY_MAX', '3G'),
           '-p', 'MemorySwapMax=0']
    try:
        if subprocess.run([sr, *cap, 'true'], capture_output=True, timeout=10).returncode != 0: return
    except (OSError, subprocess.TimeoutExpired): return
    os.environ['WORK_INBOX_SLACK_SCOPED'] = '1'
    os.execv(sr, [sr, *cap, '--', sys.executable, os.path.abspath(__file__), *argv])


# ---------- browser ----------
class NeedsLogin(Exception): pass
class Failed(Exception): pass


def _user_agent(exe):
    """The UA a visible Chromium of this version sends, so the hidden runs look like the sign-in did."""
    try:
        v = subprocess.run([exe, '--version'], capture_output=True, text=True, timeout=10).stdout
        major = re.search(r'(\d+)\.\d+\.\d+\.\d+', v).group(1)
    except (OSError, AttributeError, subprocess.TimeoutExpired):
        return None
    return f'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36'


def _open(pw, pdir, cfg, headless, offscreen=False):
    sdir = os.path.join(pdir, BROWSER_DIR)
    os.makedirs(sdir, mode=0o700, exist_ok=True); os.chmod(sdir, 0o700)
    cache = os.path.join(os.path.expanduser(os.environ.get('XDG_CACHE_HOME') or '~/.cache'), 'work-inbox',
                         'slack-browser-' + os.path.basename(pdir))
    ua = cfg.get('slack_browser_ua') or _user_agent(pw.chromium.executable_path)
    args = ['--disable-blink-features=AutomationControlled', '--no-first-run', '--no-default-browser-check',
            '--disk-cache-dir=' + cache, '--disk-cache-size=52428800']
    if not headless: args.append('--window-position=-3000,-3000' if offscreen else '--window-size=1280,860')
    kw = {'user_agent': ua} if ua else {}
    ctx = pw.chromium.launch_persistent_context(sdir, channel='chromium', headless=headless, args=args,
                                                ignore_default_args=['--enable-automation'], no_viewport=True, **kw)
    return ctx, ua


TEAMS_JS = """() => { try { const t = (JSON.parse(localStorage.getItem('localConfig_v2') || '{}').teams) || {};
  return Object.entries(t).map(([k, x]) => ({id: x.id || k, url: x.url, token: x.token})) } catch (e) { return [] } }"""
SIGNIN_URL = re.compile(r'sign[-_]?in|/checkcookie|/get-started|/ssb/signin', re.I)


def _team(teams, cfg):
    teams = [t for t in teams if (t.get('token') or '').startswith('xox')]
    want = cfg.get('slack_team_id')
    if want: return next((t for t in teams if t.get('id') == want), None)
    host = urllib.parse.urlparse(cfg.get('slack_url') or '').netloc
    if host:
        hit = next((t for t in teams if urllib.parse.urlparse(t.get('url') or '').netloc == host), None)
        if hit: return hit
    return teams[0] if len(teams) == 1 else None


def _slack_cookies(ctx):
    return {c['name']: c for c in ctx.cookies('https://slack.com/api/')}


def _cookie_dbd_exp(ck):
    c = ck.get('dbd')
    if not c: return None
    m = DBD.match(urllib.parse.unquote(c['value']))
    return int(m.group(1)) if m else (int(c['expires']) if c.get('expires', -1) > 0 else None)


def _start_url(cfg, signing_in=False):
    """The web client of the team; to sign in, the workspace's own address (its sign-in page names the workspace)."""
    if signing_in and cfg.get('slack_url'): return cfg['slack_url']
    if cfg.get('slack_team_id'): return 'https://app.slack.com/client/' + cfg['slack_team_id']
    return cfg.get('slack_url') or 'https://app.slack.com/'


def _wait_boot(ctx, page, cfg, seconds, interactive, log):
    """Until the Slack client has booted: the team's token is in localStorage and the `d` cookie exists."""
    end, signin_since, pushed = time.time() + seconds, None, False
    while time.time() < end:
        pages = [p for p in ctx.pages if not p.is_closed()]
        if not pages:
            raise Failed('a janela foi fechada antes de o Slack abrir')
        if page.is_closed(): page = pages[-1]
        team = None
        for p in [page] + [x for x in pages if x is not page]:   # the sign-in may end in another tab (SSO, magic link)
            try: team = _team(p.evaluate(TEAMS_JS), cfg)
            except Exception: team = None      # the page is navigating
            if team: page = p; break
        if team and 'd' in _slack_cookies(ctx): return team, page
        url = page.url
        if interactive:
            # after the sign-in Slack stops on "open the desktop app": go on to the web client
            if not pushed and '/ssb/redirect' in url and cfg.get('slack_team_id'):
                pushed = True
                try: page.goto(_start_url(cfg), wait_until='domcontentloaded')
                except Exception: pass
        elif SIGNIN_URL.search(urllib.parse.urlparse(url).path or '') or \
                (cfg.get('slack_url') and url.rstrip('/') == cfg['slack_url'].rstrip('/')):
            signin_since = signin_since or time.time()
            if time.time() - signin_since > 6: raise NeedsLogin()
        else:
            signin_since = None
        page.wait_for_timeout(500)
    if interactive: raise Failed(f'o login nao terminou em {seconds // 60} min')
    raise NeedsLogin() if signin_since else Failed(f'o Slack nao abriu em {seconds} s ({urllib.parse.urlparse(page.url).path[:40]})')


def _wait_dbd(ctx, page, before, log):
    """After the boot: give Slack a few seconds to hand out a dbd that outlives the saved one."""
    def fresh():
        exp = _cookie_dbd_exp(_slack_cookies(ctx))
        return exp is not None and exp - time.time() > 2 * DUE_S and (before is None or exp > before)
    for attempt in (1, 2):
        end = time.time() + 8
        while time.time() < end:
            if fresh(): return
            page.wait_for_timeout(500)
        if 'dbd' not in _slack_cookies(ctx): return        # this workspace does not use dbd
        if attempt == 1:
            log('dbd ainda nao renovado; recarregando a pagina')
            try: page.reload(wait_until='domcontentloaded')
            except Exception: return


def auth_test(token, d, extras, ua, opener=urllib.request.urlopen):
    req = urllib.request.Request('https://slack.com/api/auth.test', data=urllib.parse.urlencode({'token': token}).encode(),
                                 headers={'Cookie': cookie_header(d, extras), 'User-Agent': ua or FALLBACK_UA,
                                          'Content-Type': 'application/x-www-form-urlencoded'}, method='POST')
    try:
        with opener(req, timeout=30) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        return {'ok': False, 'error': f'HTTP {e.code}'}


def _harvest(ctx, page, pdir, cfg, team, ua, log):
    """Copies the session out of the browser into config.json, only after auth.test accepts it."""
    before = dbd_expiry(cfg)
    _wait_dbd(ctx, page, before, log)
    ck = _slack_cookies(ctx)
    d = ck['d']['value']
    extras = {k: c['value'] for k, c in ck.items() if k != 'd' and not SKIP_COOKIES.match(k) and _safe(k, c['value'])}
    me = auth_test(team['token'], d, extras, ua)
    if not me.get('ok'):
        raise Failed(f"o Slack recusou a sessao tirada do navegador ({me.get('error')}); nada foi gravado")
    cfg = load(pdir)                                   # someone may have written other keys meanwhile
    cfg.update({'slack_token': team['token'], 'slack_cookie': d, 'slack_cookies': extras, 'slack_team_id': team['id'],
                'slack_session_at': datetime.now(timezone.utc).isoformat()})
    exp = _cookie_dbd_exp(ck)
    if exp: cfg['slack_dbd_exp'] = exp
    else: cfg.pop('slack_dbd_exp', None)
    if ua: cfg['slack_browser_ua'] = ua
    for k, v in (('slack_workspace', me.get('team')), ('slack_url', me.get('url')), ('slack_user', me.get('user')),
                 ('slack_user_id', me.get('user_id'))):
        if v: cfg[k] = v
    cfg.setdefault('conta', f"{me.get('user')}@{me.get('team')} (slack)")
    save(pdir, cfg)
    return {'user': me.get('user'), 'team': me.get('team'), 'token': tail(team['token']), 'd': tail(d),
            'cookies': sorted(extras), 'dbd_before': before, 'dbd_after': dbd_expiry(cfg)}


def _line(r):
    dbd = f"dbd vence {when(r['dbd_after'])}, antes {when(r['dbd_before'])}" if r['dbd_after'] else 'sem dbd neste workspace'
    return (f"sessao do Slack ok: {r['user']} em {r['team']}; token {r['token']}, d {r['d']}, "
            f"cookies {', '.join(r['cookies']) or '-'}; {dbd}")


def _lock(pdir):
    f = open(os.path.join(pdir, LOCK), 'w')
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def _debug_hook(page, log):
    def on(resp):
        try:
            if 'dbd=' in (resp.all_headers().get('set-cookie') or ''):
                log(f'dbd veio de {resp.request.method} {resp.url.split("?")[0][:100]} ({resp.status})')
        except Exception: pass
    page.on('response', on)


def _browser_refresh(pdir, headless=True, offscreen=False, debug=False, log=lambda s: None):
    from playwright.sync_api import sync_playwright
    cfg = load(pdir)
    with sync_playwright() as pw:
        ctx, ua = _open(pw, pdir, cfg, headless, offscreen)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if debug: _debug_hook(page, log)
            page.goto(_start_url(cfg), wait_until='domcontentloaded', timeout=45000)
            team, page = _wait_boot(ctx, page, cfg, 40, False, log)
            return _harvest(ctx, page, pdir, cfg, team, ua, log)
        finally:
            ctx.close()


def refresh(profile, pdir, force=False, if_due=False, debug=False, log=print):
    if not has_session(pdir):
        log('perfil sem sessao de navegador do Slack; ' + login_hint(profile)); return EXIT_LOGIN
    with _lock(pdir):
        cfg = load(pdir)
        if if_due and not due(cfg):
            log(f'dbd vence {when(dbd_expiry(cfg))}: nada a renovar'); return 0
        try: age = time.time() - datetime.fromisoformat(cfg.get('slack_session_at', '')).timestamp()
        except ValueError: age = None
        if not force and age is not None and age < RECENT_S and not due(cfg):
            log(f'sessao renovada ha {int(age)} s por outro processo: reaproveitada'); return 0
        ok, mem = memory_ok()
        if not ok:
            log('renovacao da sessao do Slack adiada: ' + mem); return EXIT_MEM
        headed = bool(cfg.get('slack_session_headed'))
        try:
            try:
                r = _browser_refresh(pdir, headless=not headed, offscreen=headed, debug=debug, log=log)
            except (NeedsLogin, Failed) as e:
                # Slack may treat the hidden browser differently from the window the user signed in with: before
                # giving up, once, the same browser with a window off screen. What works is remembered.
                if headed or not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')): raise
                log(f"sem janela nao deu ({'pede login' if isinstance(e, NeedsLogin) else e}); tentando com a janela fora da tela")
                r = _browser_refresh(pdir, headless=False, offscreen=True, debug=debug, log=log)
                c2 = load(pdir); c2['slack_session_headed'] = True; save(pdir, c2)
        except NeedsLogin:
            msg = 'a sessao do navegador do Slack venceu; ' + login_hint(profile)
            _write_fail(pdir, EXIT_LOGIN, msg); log(msg); return EXIT_LOGIN
        except Exception as e:                           # Playwright missing, browser crash, Failed
            msg = f'a renovacao da sessao do Slack falhou: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}'
            _write_fail(pdir, EXIT_FAIL, msg); log(msg); return EXIT_FAIL
        _write_fail(pdir, 0, '')
        log(_line(r)); return 0


def login(profile, pdir, url=None, team=None, debug=False, log=print):
    from playwright.sync_api import sync_playwright
    os.makedirs(pdir, mode=0o700, exist_ok=True)
    if not os.path.exists(os.path.join(pdir, 'config.json')): save(pdir, {'paths': []})
    cfg = load(pdir)
    if url: cfg['slack_url'] = url
    if team: cfg['slack_team_id'] = team
    if url or team: save(pdir, cfg)
    ok, mem = memory_ok()
    if not ok:
        log('login adiado: ' + mem); return EXIT_MEM
    with _lock(pdir):
        log('Uma janela do Chromium vai abrir no Slack. Entre com a sua conta (se o Google recusar este navegador, use '
            '"Sign in with email" e o codigo que chega por e-mail). Se aparecer "abrir o app do Slack", escolha usar o '
            'Slack no navegador. A janela fecha sozinha quando o Slack abrir (ate 10 min).')
        try:
            with sync_playwright() as pw:
                ctx, ua = _open(pw, pdir, cfg, headless=False)
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    if debug: _debug_hook(page, log)
                    page.goto(_start_url(cfg, signing_in=True), wait_until='domcontentloaded', timeout=60000)
                    t, page = _wait_boot(ctx, page, cfg, 600, True, log)
                    r = _harvest(ctx, page, pdir, cfg, t, ua, log)
                finally:
                    ctx.close()
        except Exception as e:
            log(f'login nao concluido: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}'); return EXIT_FAIL
        _write_fail(pdir, 0, '')
        log('1/2 login: ' + _line(r))
        # reopen hidden: the saved session must open without anyone, and the dbd expiry is compared (seconds after
        # the sign-in Slack usually has no reason to hand out a new one yet; the line says which of the two happened)
        time.sleep(3)
        for headed in (False, True):
            try:
                r2 = _browser_refresh(pdir, headless=not headed, offscreen=headed, debug=debug, log=log)
            except Exception as e:
                log(f"2/2 renovacao {'com janela fora da tela' if headed else 'sem janela'} falhou: "
                    f"{'pede login de novo' if isinstance(e, NeedsLogin) else str(e).splitlines()[0][:200]}")
                continue
            cfg = load(pdir)
            if headed: cfg['slack_session_headed'] = True
            else: cfg.pop('slack_session_headed', None)
            save(pdir, cfg)
            como = 'com janela fora da tela' if headed else 'sem janela'
            if r2['dbd_after'] and r['dbd_after'] and r2['dbd_after'] > r['dbd_after']:
                log(f'2/2 renovacao {como}: o dbd ganhou vencimento mais tarde. ' + _line(r2))
            elif r2['dbd_after']:
                log(f'2/2 o navegador reabriu {como} ja logado e o auth.test passou, mas o dbd ainda e o do login (vence '
                    f"{when(r2['dbd_after'])}): a renovacao so se confirma perto do vencimento. Conferir depois com --status, "
                    '--force --debug e --status de novo.')
            else:
                log(f'2/2 o navegador reabriu {como} ja logado e o auth.test passou; este workspace nao usa dbd.')
            return 0
        log('O login foi gravado, mas a renovacao sozinha nao funcionou: a sessao vale ate o dbd vencer.')
        return EXIT_FAIL


def status(profile, pdir, log=print):
    cfg = load(pdir)
    f = _read_fail(pdir)
    log(f"perfil {profile}: {cfg.get('slack_user', '?')} @ {cfg.get('slack_workspace', '?')}; "
        f"token {tail(cfg.get('slack_token'))}, d {tail(cfg.get('slack_cookie'))}, "
        f"cookies {', '.join(sorted(cfg.get('slack_cookies') or {})) or '-'}; dbd vence {when(dbd_expiry(cfg))}; "
        f"sessao de navegador: {'sim' if has_session(pdir) else 'nao'}; ultima renovacao {cfg.get('slack_session_at', '-')}"
        + (f"; ultima falha: {f.get('msg')}" if f else ''))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--profile', default=inbox_paths.env_profile())
    ap.add_argument('--login', action='store_true', help='sign in once, in a visible window')
    ap.add_argument('--url', help='workspace address for --login on a new profile (https://acme.slack.com/)')
    ap.add_argument('--team', help='team id (T...) for --login, when the profile does not have it yet')
    ap.add_argument('--if-due', action='store_true', help='refresh only when dbd is about to expire')
    ap.add_argument('--force', action='store_true', help='refresh even right after another refresh')
    ap.add_argument('--status', action='store_true')
    ap.add_argument('--debug', action='store_true', help='say which response handed out dbd (no values)')
    a = ap.parse_args(argv)
    if not a.profile: ap.error('--profile e obrigatorio')
    if not re.fullmatch(r'[A-Za-z0-9._-]+', a.profile): ap.error('nome de perfil invalido')
    pdir = profile_dir(a.profile)
    if not a.login and not os.path.isfile(os.path.join(pdir, 'config.json')):
        print(f"perfil '{a.profile}' nao existe em {os.path.dirname(pdir)}", file=sys.stderr); return EXIT_FAIL
    log = lambda s: print(s, file=sys.stderr, flush=True)
    if a.status: return status(a.profile, pdir, print)
    if not a.login and a.if_due and not due(load(pdir)):
        print(f'dbd vence {when(dbd_expiry(load(pdir)))}: nada a renovar'); return 0
    _scoped(argv)
    if a.login: return login(a.profile, pdir, a.url, a.team, a.debug, log)
    return refresh(a.profile, pdir, a.force, a.if_due, a.debug, log)


if __name__ == '__main__':
    sys.exit(main())

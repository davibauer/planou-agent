#!/usr/bin/env python3
"""Sends ONE Teams chat message, only with --confirmo (the user's explicit "envia" for that very message).

  echo "texto" | teams_send.py --profile <perfil> --to "<chat por nome, topico ou link>" --text - [--reply-to <id>] --confirmo

Without --confirmo nothing goes out: it prints the preview (profile, resolved chat and the Teams HTML) and exits 3, with
no network call at all. Refusals (exit 2, nothing sent): no explicit --profile, more than one --to or chat id, a --to that
matches more than one chat (the options are listed), empty text, text over ~28 KB, and text with an attribution
("claude.ai", "Claude-Session", "Co-Authored-By", "Generated with Claude", also with spaces, underscores, markdown or
invisible characters in between, checked after NFKC).

Route: the Teams desktop session of the profile (teams_web.py, chat service at teams.microsoft.com/api/chatsvc, the
same Bearer and locked refresh-token rotation as images and presence). The Power Automate connector that teams_pull
reads through has no reply in chats (only in channels), so it cannot honor --reply-to. One POST, never retried: a
timeout after the server accepted the message would otherwise send it twice. Exit 1 when the send fails (a broken
response after the POST says the server may have received it).

Text: line breaks, "- "/"* " bullets, "1." numbered lists, ``` code blocks, `inline code` and **bold**, everything else
escaped. --reply-to <message id> (the id teams_pull --json prints) quotes that message of the same chat, the way the
Teams client does; the id must be among the chat's latest 200 messages.

After sending: message id, time and chat on stdout.
"""
import argparse, html, http.client, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import datetime
from typing import NoReturn

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MAX_BYTES = 28000          # the Teams message limit is ~28 KB
# separators allowed inside each pair, so spaces, underscores and markdown ([...], **...**, `...`) do not slip through.
# The domain: ".ai" with any separator; ".com" glued to the name (markdown, backticks) or with a space before the dot,
# so a sentence ending in the name followed by one starting with "Com" (or "..." and "com") is not refused.
ATTRIBUTION = re.compile(r'claude\W*\.\W*ai\b|claude[^\w\s]*\.[^\w\s]*com\b|claude\W*\s\W*\.\W*com\b'
                         r'|claude[\W_]*session|co[\W_]*authored[\W_]*by|generated\W+with\W+claude', re.I)
REFUSE, PREVIEW, FAILED = 2, 3, 1


def refuse(msg, code=REFUSE) -> NoReturn:
    print(f'recusado: {msg}. Nada foi enviado.', file=sys.stderr)
    sys.exit(code)


def _visible(text):
    """NFKC, then every format character (Unicode category Cf: zero width, soft hyphen, bidi controls) taken out."""
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if unicodedata.category(c) != 'Cf')


def attribution(text):
    """The attribution found in `text`, or None. Checked after NFKC and without invisible format characters, on the
    text as it is and with the HTML tags taken out (`<b>` between the words would otherwise hide it)."""
    for t in (text, _plain(text)):
        m = ATTRIBUTION.search(_visible(t))
        if m:
            return m.group(0)
    return None


# ---- text -> Teams HTML ---------------------------------------------------------------------------------------------

def _inline(s):
    """Escapes one line and applies `code` and **bold**."""
    parts = re.split(r'(`[^`\n]+`)', s)
    out = []
    for p in parts:
        if len(p) > 1 and p.startswith('`') and p.endswith('`'):
            out.append(f'<code>{html.escape(p[1:-1], quote=False)}</code>')
        else:
            e = html.escape(p, quote=False)
            out.append(re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', e))
    return ''.join(out)


BULLET = re.compile(r'^\s*[-*•]\s+(.*)$')
NUMBER = re.compile(r'^\s*\d+[.)]\s+(.*)$')


def to_html(text):
    """Plain text with light markdown -> the HTML of a Teams message."""
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    out, para, i = [], [], 0

    def flush():
        if para:
            out.append('<p>' + '<br>'.join(_inline(l) for l in para) + '</p>')
            para.clear()

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith('```'):
            flush()
            block, i = [], i + 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                block.append(lines[i]); i += 1
            i += 1                                      # closing fence (or end of text)
            out.append('<pre><code>' + html.escape('\n'.join(block), quote=False) + '</code></pre>')
            continue
        for rx, tag in ((BULLET, 'ul'), (NUMBER, 'ol')):
            if rx.match(line):
                flush()
                items = []
                while i < len(lines) and (item := rx.match(lines[i])):
                    items.append('<li>' + _inline(item.group(1)) + '</li>'); i += 1
                out.append(f'<{tag}>' + ''.join(items) + f'</{tag}>')
                break
        else:
            if line.strip():
                para.append(line.rstrip())
            else:
                flush()
            i += 1
    flush()
    return ''.join(out)


# ---- chat ------------------------------------------------------------------------------------------------------------

def resolve_strict(tp, to):
    """Exactly one chat or a refusal. A name matching several chats lists them and sends nothing; a single chat whose
    whole name equals the query (no case, no accents) wins over the longer ones."""
    if len(set(tp.CHAT_ID.findall(urllib.parse.unquote(to)))) > 1:
        refuse('--to tem mais de um chat; uma mensagem por chamada, num chat so\'')
    cands = tp.candidatos(to)
    if not cands:
        try:
            tp.resolve(to)                              # exits with the "not in this profile / in profile X" hint
        except SystemExit as e:
            refuse(str(e.code).rstrip('.'))
        refuse(f"nenhum chat bate com '{to}'")
    if len(cands) > 1:
        exatos = [c for c in cands if tp.sem_acento(c['nome']).strip() == tp.sem_acento(to).strip()]
        if len(exatos) == 1:
            return exatos[0]
        linhas = '\n'.join(f"   - {c['nome']} ({c.get('ultimo') or '?'})  {c['id']}"
                           for c in sorted(cands, key=lambda c: c.get('ultimo') or '', reverse=True))
        print(f"'{to}' bate com {len(cands)} chats:\n{linhas}", file=sys.stderr)
        refuse('--to ambiguo; repetir com o link ou o id do chat certo')
    return cands[0]


# ---- chat service ----------------------------------------------------------------------------------------------------

def _plain(content):
    t = re.sub(r'<br\s*/?>|</p>|</div>|</li>', ' ', content or '', flags=re.I)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', t))).strip()


def find_message(tw, perfil, chat_id, msg_id):
    """The message `msg_id` among the chat's latest 200 (one GET), or None."""
    url = f"{tw.chatsvc_base(perfil)}/{urllib.parse.quote(chat_id, safe='')}/messages?view=msnp24Equivalent&pageSize=200"
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + tw.token_asm(perfil)})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return next((m for m in d.get('messages', []) if str(m.get('id')) == str(msg_id)), None)


def quote_html(m):
    """Quote reply block as the Teams client writes it."""
    mid = html.escape(str(m.get('id')))
    mri = html.escape((m.get('from') or '').rsplit('/', 1)[-1])
    nome = html.escape(m.get('imdisplayname') or '')
    prev = _plain(m.get('content'))
    prev = html.escape(prev[:200] + ('...' if len(prev) > 200 else ''), quote=False)
    return (f'<blockquote itemscope="" itemtype="http://schema.skype.com/Reply" itemid="{mid}">'
            f'<strong itemprop="mri" itemid="{mri}">{nome}</strong><span itemprop="time" itemid="{mid}"></span>'
            f'<p itemprop="preview">{prev}</p></blockquote>')


def post(tw, perfil, chat_id, content, me):
    """One POST, no retry. Returns (message id, server time or None, clientmessageid)."""
    cmid = str(int(time.time() * 1000)) + str(os.getpid() % 1000).zfill(3)
    body = {'content': content, 'messagetype': 'RichText/Html', 'contenttype': 'text', 'amsreferences': [],
            'clientmessageid': cmid, 'imdisplayname': me or '', 'properties': {'importance': '', 'subject': ''}}
    url = f"{tw.chatsvc_base(perfil)}/{urllib.parse.quote(chat_id, safe='')}/messages"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST',
                                 headers={'Authorization': 'Bearer ' + tw.token_asm(perfil),
                                          'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        status, location, raw = r.status, r.headers.get('Location') or '', r.read()
    if not 200 <= status < 300:
        raise RuntimeError(f'HTTP {status}')
    try: d = json.loads(raw or b'{}')
    except ValueError: d = {}
    arrival = d.get('OriginalArrivalTime')
    mid = d.get('id') or (location.rstrip('/').rsplit('/', 1)[-1] if '/messages/' in location else None) or arrival
    return (str(mid) if mid else None), arrival, cmid


# ---- main ------------------------------------------------------------------------------------------------------------

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(description='Envia UMA mensagem num chat do Teams, so com --confirmo.')
    ap.add_argument('--profile', required=True, help='perfil/conta em ~/.config/work-inbox/profiles/ (obrigatorio)')
    ap.add_argument('--to', action='append', required=True, help='chat por nome, topico, link ou id')
    ap.add_argument('--text', required=True, help='"-" = texto do stdin')
    ap.add_argument('--reply-to', help='id da mensagem do mesmo chat a citar')
    ap.add_argument('--confirmo', action='store_true', help='o usuario pediu o envio desta mensagem')
    a = ap.parse_args(argv)
    if len(a.to) > 1:
        refuse('mais de um --to; uma mensagem por chamada, num chat so\'')
    if a.text != '-':
        refuse('--text aceita so\' "-" (o texto vem do stdin)')
    text = sys.stdin.read().strip('\n')
    if not text.strip():
        refuse('texto vazio')
    achou = attribution(text)
    if achou:
        refuse(f'o texto tem atribuicao ("{achou}"); tire e repita')
    if a.reply_to and not re.fullmatch(r'[0-9A-Za-z:._@-]{1,80}', a.reply_to):
        refuse('--reply-to nao parece um id de mensagem')

    sys.argv = [sys.argv[0], '--profile', a.profile]   # teams_pull picks the profile from argv when imported
    import teams_pull as tp
    import teams_web as tw
    chat = resolve_strict(tp, a.to[0])
    corpo = to_html(text)
    if attribution(corpo):
        refuse('o HTML tem atribuicao')
    if len(corpo.encode()) > MAX_BYTES:
        refuse(f'mensagem com {len(corpo.encode())} bytes; o Teams aceita ~{MAX_BYTES}')
    cred = tw.cred_path(tp.PERFIL)

    if not a.confirmo:
        print(f"PREVIA (nada enviado)\nperfil: {tp.PERFIL}\nchat: {chat['nome']}  ({chat['id']})")
        if a.reply_to:
            print(f'cita: a mensagem {a.reply_to} deste chat (autor e trecho lidos so\' no envio)')
        if chat['nome'] == '(chat por id)':
            print('aviso: chat fora do cache, sem nome; rodar teams_pull.py --refresh para dizer o destinatario antes do envio')
        if not os.path.exists(cred):
            print(f'aviso: o perfil nao tem a sessao do Teams desktop ({cred}); o envio vai recusar')
        print(f'html: {corpo}')
        print('Para enviar: o pedido explicito do usuario para ESTA mensagem, e repetir com --confirmo.', file=sys.stderr)
        sys.exit(PREVIEW)

    if not os.path.exists(cred):
        refuse(f'o perfil nao tem a sessao do Teams desktop ({cred}); ver a secao "Imagens e presenca" do SKILL.md')
    if chat['nome'] == '(chat por id)':
        print('aviso: chat fora do cache, sem nome conhecido; o envio vai para o id informado', file=sys.stderr)
    conteudo = corpo
    if a.reply_to:
        try:
            m = find_message(tw, tp.PERFIL, chat['id'], a.reply_to)
        except (urllib.error.URLError, http.client.HTTPException, RuntimeError, OSError, ValueError) as e:
            refuse(f'nao consegui ler o chat para achar a mensagem citada ({type(e).__name__}: {str(e)[:120]})', FAILED)
        if not m:
            refuse(f'a mensagem {a.reply_to} nao esta entre as 200 ultimas deste chat')
        conteudo = quote_html(m) + corpo
        if attribution(conteudo):
            refuse('a mensagem citada tem atribuicao')
    try:
        mid, arrival, cmid = post(tw, tp.PERFIL, chat['id'], conteudo, tp.cfg().get('me'))
    except urllib.error.HTTPError as e:
        print(f'falhou: HTTP {e.code} do Teams ({e.read()[:160].decode(errors="replace")}). Nao repito sozinho: '
              f'conferir no Teams se a mensagem entrou antes de tentar de novo.', file=sys.stderr)
        sys.exit(FAILED)
    except http.client.HTTPException as e:              # e.g. IncompleteRead: the POST went out, the answer broke
        print(f'falhou ao ler a resposta ({type(e).__name__}): o servidor pode ter recebido a mensagem. Nao repito '
              f'sozinho: confira no Teams antes de reenviar.', file=sys.stderr)
        sys.exit(FAILED)
    except (urllib.error.URLError, RuntimeError, OSError) as e:
        print(f'falhou: {type(e).__name__}: {str(e)[:160]}. Nao repito sozinho: conferir no Teams se a mensagem '
              f'entrou antes de tentar de novo.', file=sys.stderr)
        sys.exit(FAILED)
    try: quando = datetime.fromtimestamp(int(arrival) / 1000).astimezone() if arrival else datetime.now().astimezone()
    except (TypeError, ValueError): quando = datetime.now().astimezone()
    print(f"enviada: id {mid or '(sem id na resposta)'} | {quando.strftime('%d/%m/%Y %H:%M')} | "
          f"{chat['nome']} ({chat['id']}) | clientmessageid {cmid}")


if __name__ == '__main__':
    main()

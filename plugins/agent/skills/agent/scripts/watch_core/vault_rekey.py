"""A new vault key for an employee that already had one on Planou (PLN1280): the instance came to another computer
without secrets/cofre.key, or the person wanted a key per computer. Planou drops every envelope sealed for the old key
(`grants_removed`) and only the person can seal them again, in her browser. So the names are read BEFORE the new public
key goes up (GET /v1/vault/credentials answers whatever the key on this computer), the output says which accesses fell
and an alert on Planou lists them, with where to click.

  register(root, client, host, instance)   vault.register plus `previous` (Planou's fingerprint before, or None), `lost`
                                           ([{"slug", "name"}] that fell; [] when nothing changed) and `alert` (the
                                           code of the alert, None when none was needed or it was refused: `alert_error`;
                                           `alert_neutral` when Planou kept only its neutral title)
  lines(res, instance)                     what to tell, in pt-BR (names only)

The alert goes with the agent key straight to POST /v1/asks (not through watch_core.planou: a restored instance has its
"planou" block set aside, and the vault is Planou's anyway). One alert per new fingerprint (idempotency key), and a newer
one replaces the open one (subject). Under the "minimum" confidentiality Planou keeps only the neutral title: the names
are then on this computer's output only. Never a value: this module has none.
"""
from . import vault

ALERT_CODE = 'vault_rekey'
SUBJECT = 'cofre:chave-nova'
WHERE = 'Time › Credenciais › Dar acesso'


def granted(client):
    """(fingerprint registered on Planou or None, [{"slug", "name"}] the employee may use). Raises vault.VaultError."""
    body = client.credentials()
    key = body.get('key') if isinstance(body.get('key'), dict) else {}
    creds = [{'slug': str(c.get('slug') or ''), 'name': str(c.get('name') or c.get('slug') or '')}
             for c in body.get('credentials') or [] if isinstance(c, dict)]
    return key.get('fingerprint') or None, creds


def _names(lost, limit=30):
    names = [c['name'] or c['slug'] for c in lost]
    more = len(names) - limit
    return ', '.join(names[:limit]) + (f' e mais {more}' if more > 0 else '')


def raise_alert(client, instance, fingerprint, lost, removed, host):
    """The alert of a changed key: (the code Planou gave, True when Planou kept it neutral: `warnings` in its answer,
    the "minimum" confidentiality, where the context with the names is dropped). Raises vault.VaultError."""
    n = len(lost) or int(removed or 0)
    what = _names(lost) if lost else f'{n} credencial(is) (nomes na tela)'
    body = {'kind': 'alert', 'title': f'Cofre: dar acesso de novo a {instance} ({n} credencial(is))',
            'context': (f'{instance} recebeu uma chave do cofre nova no computador {host} (impressão digital {fingerprint}). '
                        f'O acesso dele a estas credenciais caiu: {what}. Para devolver: {WHERE}, em cada uma, com o '
                        'cofre destrancado. Confira a impressão digital na ficha do funcionário antes.')[:4000],
            'alert': {'code': ALERT_CODE, 'severity': 'medium'},
            'idempotency_key': f'{instance}:alert:cofre-{fingerprint.replace(" ", "").lower()}'[:128],
            'subject': SUBJECT}
    _, res = client._call('POST', '/asks', body)
    res = res if isinstance(res, dict) else {}
    return res.get('code'), bool(res.get('warnings'))


def register(root, client, host, instance):
    pk, _sk, created = vault.load_or_create(root)
    local = vault.fingerprint(pk)
    previous, before = None, []
    try:
        previous, before = granted(client)
    except vault.VaultError:
        pass                                    # a key without vault:read, or the network: the POST below tells
    res = client.register(pk, host)
    res.update(local_fingerprint=local, created_key=created, matches=res.get('fingerprint') == local,
               previous=previous, lost=[], alert=None)
    if not (res.get('changed') and res['matches']): return res
    res['lost'] = before if previous and previous != local else []
    if not res['lost'] and not res.get('grants_removed'): return res
    try:
        res['alert'], res['alert_neutral'] = raise_alert(client, instance, local, res['lost'], res.get('grants_removed'), host)
    except vault.VaultError as e:
        res['alert_error'] = f'{e.status} {e.code}'
    return res


def lines(res, instance):
    """The lines about a changed key (empty when nothing changed)."""
    if not res.get('changed'): return []
    n = res.get('grants_removed') or 0
    out = [f'a chave mudou (antes {res.get("previous") or "outra"}): {n} acesso(s) removido(s) no Planou']
    if res.get('lost'):
        out.append('credenciais a dar de novo:')
        out += [f'  {c["slug"]}  {c["name"]}' for c in res['lost']]
    if n or res.get('lost'):
        out.append(f'a pessoa devolve o acesso no Planou: {WHERE} (cofre destrancado; o valor só abre no navegador dela)')
        if res.get('alert') and res.get('alert_neutral'):
            out.append(f'alerta aberto no Planou ({res["alert"]}) sem a lista (confidencialidade mínima: o Planou só guarda '
                       'o título neutro): passe à pessoa a lista acima')
        elif res.get('alert'): out.append(f'alerta aberto no Planou ({res["alert"]}) com a lista')
        elif res.get('alert_error'):
            out.append(f'o alerta no Planou não abriu ({res["alert_error"]}): avise a pessoa com a lista acima')
    return out

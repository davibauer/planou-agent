"""Dates of the workspace: due-date labels and month arithmetic."""
from . import config


def somar_meses(dia, meses):
    """The same day `meses` months later (works with date and datetime)."""
    total = dia.month - 1 + meses
    return dia.replace(year=dia.year + total // 12, month=total % 12 + 1)


def rotulo_vencimento(vence_em, agora):
    """Label of the task list: 'venceu', 'vence hoje', 'vence amanhã' or 'vence em N dias'."""
    if vence_em is None:
        return ''
    hoje = agora.astimezone(config.FUSO).date()
    dia = vence_em.date()
    falta = (dia - hoje).days
    if falta < 0:
        return 'venceu'
    if falta == 0:
        return 'vence hoje'
    if falta == 1:
        return 'vence amanhã'
    return f'vence em {falta} dias'

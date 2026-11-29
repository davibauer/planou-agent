"""Next occurrence of a repeating task."""
from datetime import timedelta, timezone

from . import config, datas


def proxima(vence_em, regra):
    """Due date of the next occurrence. Month steps are taken on the workspace calendar, not in UTC."""
    local = vence_em.astimezone(config.FUSO)
    if regra == 'diaria':
        nova = local + timedelta(days=1)
    elif regra == 'semanal':
        nova = local + timedelta(weeks=1)
    elif regra == 'mensal':
        nova = datas.somar_meses(local, 1)
    else:
        raise KeyError(regra)
    return nova.astimezone(timezone.utc)

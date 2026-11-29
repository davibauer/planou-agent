"""Current time of the workspace. TAREFINHA_AGORA (ISO 8601) pins it for demos and tests."""
import os
from datetime import datetime

from . import config


def agora():
    fixo = os.environ.get('TAREFINHA_AGORA')
    if fixo:
        dt = datetime.fromisoformat(fixo)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=config.FUSO)
        return dt.astimezone(config.FUSO)
    return datetime.now(config.FUSO)

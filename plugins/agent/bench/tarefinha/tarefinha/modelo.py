"""The task and its fields."""
from dataclasses import dataclass
from datetime import datetime, timezone

REPETICOES = ('diaria', 'semanal', 'mensal')


def validar_etiqueta(etiqueta):
    """Lowercase, one word. None means no tag."""
    if etiqueta is None:
        return None
    etiqueta = etiqueta.strip().lower()
    if not etiqueta or ' ' in etiqueta:
        raise ValueError(f'etiqueta inválida: {etiqueta!r}')
    return etiqueta


def validar_repeticao(repeticao):
    if repeticao is not None and repeticao not in REPETICOES:
        raise ValueError(f'repetição inválida: {repeticao!r}')
    return repeticao


@dataclass
class Tarefa:
    id: int
    titulo: str
    dono: str
    workspace: str
    vence_em: datetime | None = None   # timezone-aware; stored in UTC
    etiqueta: str | None = None
    repeticao: str | None = None
    concluida: bool = False

    def __post_init__(self):
        if self.vence_em is not None and self.vence_em.tzinfo is None:
            raise ValueError('vence_em precisa de fuso')
        self.etiqueta = validar_etiqueta(self.etiqueta)
        self.repeticao = validar_repeticao(self.repeticao)

    def para_dict(self):
        return {
            'id': self.id,
            'titulo': self.titulo,
            'dono': self.dono,
            'workspace': self.workspace,
            'vence_em': self.vence_em.astimezone(timezone.utc).isoformat() if self.vence_em else None,
            'etiqueta': self.etiqueta,
            'repeticao': self.repeticao,
            'concluida': self.concluida,
        }

    @classmethod
    def de_dict(cls, d):
        vence = d.get('vence_em')
        return cls(
            id=d['id'],
            titulo=d['titulo'],
            dono=d['dono'],
            workspace=d['workspace'],
            vence_em=datetime.fromisoformat(vence) if vence else None,
            etiqueta=d.get('etiqueta'),
            repeticao=d.get('repeticao'),
            concluida=d.get('concluida', False),
        )

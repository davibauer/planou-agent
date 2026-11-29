"""Actions that touch more than one task."""
import logging

from . import armazem, repeticao

log = logging.getLogger('tarefinha')


def concluir(caminho, workspace, tarefa_id):
    """Marks the task done. A repeating task gets its next occurrence, which is returned (None otherwise)."""
    tarefa = next((t for t in armazem.listar(caminho, workspace) if t.id == tarefa_id), None)
    if tarefa is None:
        raise KeyError(tarefa_id)
    tarefa.concluida = True
    armazem.atualizar(caminho, tarefa)
    if not tarefa.repeticao or tarefa.vence_em is None:
        return None
    try:
        vence = repeticao.proxima(tarefa.vence_em, tarefa.repeticao)
    except ValueError:
        log.warning('repetição ignorada na tarefa %s', tarefa.id)
        return None
    return armazem.adicionar(caminho, workspace, tarefa.dono, tarefa.titulo, vence_em=vence,
                             etiqueta=tarefa.etiqueta, repeticao=tarefa.repeticao)

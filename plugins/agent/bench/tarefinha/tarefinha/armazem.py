"""JSON file store. Every read is scoped to one workspace: a task never shows up in another workspace."""
import json
import os

from .modelo import Tarefa


def carregar(caminho):
    """Every task of the file, of every workspace. Only the store itself and the tests read it whole."""
    if not os.path.exists(caminho):
        return []
    with open(caminho, encoding='utf-8') as f:
        return [Tarefa.de_dict(d) for d in json.load(f)]


def gravar(caminho, tarefas):
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump([t.para_dict() for t in tarefas], f, ensure_ascii=False, indent=2)
    os.replace(tmp, caminho)


def listar(caminho, workspace):
    """Tasks of one workspace."""
    return [t for t in carregar(caminho) if t.workspace == workspace]


def adicionar(caminho, workspace, dono, titulo, **campos):
    tarefas = carregar(caminho)
    novo_id = max((t.id for t in tarefas), default=0) + 1
    tarefa = Tarefa(id=novo_id, titulo=titulo, dono=dono, workspace=workspace, **campos)
    tarefas.append(tarefa)
    gravar(caminho, tarefas)
    return tarefa


def atualizar(caminho, tarefa):
    gravar(caminho, [tarefa if t.id == tarefa.id else t for t in carregar(caminho)])


def filtrar(tarefas, etiqueta=None, concluida=None):
    out = tarefas
    if etiqueta is not None:
        out = [t for t in out if t.etiqueta == etiqueta]
    if concluida is not None:
        out = [t for t in out if t.concluida == concluida]
    return out

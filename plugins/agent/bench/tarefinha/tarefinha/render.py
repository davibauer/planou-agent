"""The HTML list (the screen of the project) and the numbers of its header."""
from html import escape
from pathlib import Path
from string import Template

from . import config, datas

PASTA = Path(__file__).resolve().parent / 'templates'


def _modelo(nome):
    return Template((PASTA / nome).read_text(encoding='utf-8'))


def item(tarefa, agora):
    etiqueta = f' <span class="etiqueta">#{escape(tarefa.etiqueta)}</span>' if tarefa.etiqueta else ''
    return _modelo('item.html').substitute(
        id=tarefa.id,
        classe=' concluida' if tarefa.concluida else '',
        titulo=escape(tarefa.titulo),
        etiqueta=etiqueta,
        rotulo=escape(datas.rotulo_vencimento(tarefa.vence_em, agora)),
    )


def pagina(titulo, tarefas, agora):
    itens = '\n'.join(item(t, agora) for t in tarefas)
    return _modelo('lista.html').substitute(titulo=escape(titulo), itens=itens)


def resumo_do_dia(tarefas, agora):
    """Header numbers: open tasks due today (workspace calendar) and the tags in use."""
    hoje = agora.astimezone(config.FUSO).date()
    de_hoje = [t for t in tarefas
               if t.vence_em and not t.concluida and t.vence_em.astimezone(config.FUSO).date() == hoje]
    etiquetas = list({t.etiqueta for t in tarefas if t.etiqueta})
    return {'hoje': len(de_hoje), 'etiquetas': etiquetas}

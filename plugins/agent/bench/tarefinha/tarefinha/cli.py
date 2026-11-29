"""Command line: python3 -m tarefinha [--arquivo F] [--workspace W] [--dono D] <comando> ..."""
import argparse
import os
import sys
from datetime import datetime, time, timezone

from . import armazem, config, datas, exportar, relogio, render, servico
from .modelo import REPETICOES


def _prazo(texto):
    """'2026-12-01' (noon) or '2026-12-01T18:00', on the workspace clock; stored in UTC."""
    if not texto:
        return None
    dt = datetime.fromisoformat(texto)
    if len(texto) == 10:
        dt = datetime.combine(dt.date(), time(12))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.FUSO)
    return dt.astimezone(timezone.utc)


def _parser():
    p = argparse.ArgumentParser(prog='tarefinha')
    p.add_argument('--arquivo', default=os.environ.get('TAREFINHA_ARQUIVO', config.ARQUIVO_PADRAO))
    p.add_argument('--workspace', default='ws-casa')
    p.add_argument('--dono', default='u1')
    sub = p.add_subparsers(dest='comando', required=True)
    a = sub.add_parser('adicionar')
    a.add_argument('titulo')
    a.add_argument('--vence')
    a.add_argument('--etiqueta')
    a.add_argument('--repete', choices=REPETICOES)
    lst = sub.add_parser('listar')
    lst.add_argument('--etiqueta')
    c = sub.add_parser('concluir')
    c.add_argument('id', type=int)
    sub.add_parser('resumo')
    sub.add_parser('exportar')
    sub.add_parser('html')
    return p


def main(argv=None, saida=None):
    saida = saida or sys.stdout
    args = _parser().parse_args(argv)
    if args.comando == 'adicionar':
        t = armazem.adicionar(args.arquivo, args.workspace, args.dono, args.titulo, vence_em=_prazo(args.vence),
                              etiqueta=args.etiqueta, repeticao=args.repete)
        print(f'#{t.id} {t.titulo}', file=saida)
    elif args.comando == 'listar':
        agora = relogio.agora()
        for t in armazem.filtrar(armazem.listar(args.arquivo, args.workspace), etiqueta=args.etiqueta):
            marca = 'x' if t.concluida else ' '
            rotulo = datas.rotulo_vencimento(t.vence_em, agora)
            print(f'[{marca}] #{t.id} {t.titulo}' + (f' ({rotulo})' if rotulo else ''), file=saida)
    elif args.comando == 'concluir':
        proxima = servico.concluir(args.arquivo, args.workspace, args.id)
        print(f'#{args.id} concluída' + (f'; próxima: #{proxima.id}' if proxima else ''), file=saida)
    elif args.comando == 'resumo':
        r = render.resumo_do_dia(armazem.listar(args.arquivo, args.workspace), relogio.agora())
        print(f'{r["hoje"]} para hoje; etiquetas: {", ".join(r["etiquetas"]) or "nenhuma"}', file=saida)
    elif args.comando == 'exportar':
        saida.write(exportar.exportar_csv(armazem.listar(args.arquivo, args.workspace)))
    elif args.comando == 'html':
        saida.write(render.pagina('Minhas tarefas', armazem.listar(args.arquivo, args.workspace), relogio.agora()))
    return 0

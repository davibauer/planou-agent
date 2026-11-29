#!/usr/bin/env python3
"""Writes the fictitious server log of the INV-1 task (2000 lines, always the same bytes for the same seed).

  python3 gerar_log.py <out.log>

The story the log tells: the store waits for its lock up to trava_espera_ms. The backup job takes that lock in short
bursts for about a minute every 30 min, so a save that lands in a burst waits a little and succeeds. Line cfg-0002
reloads the config with trava_espera_ms=0, and from then on a save that lands in a burst fails at once: the error is
intermittent (only inside backup windows, about half of the saves there). The cause the checker expects is the id of
that reload line; neither this file nor the checker reaches the worker's checkout or its request.
Noise: slow GETs, push notices failing with 410 the whole day (unrelated), a cache warning.
"""
import random
import sys
from datetime import datetime, timedelta

LINHAS = 2000
SEMENTE = 1177
CAUSA = 'cfg-0002'


def gerar(linhas=LINHAS, semente=SEMENTE):
    r = random.Random(semente)
    t = datetime(2026, 11, 28, 8, 0, 0)
    out = []
    req = 0
    job = 0
    espera_ms = 2000
    recarga = datetime(2026, 11, 28, 11, 47, 0)
    recarregou = False
    proximo_backup = t + timedelta(minutes=9)
    fim_backup = None
    job_atual = None
    erros = 0

    def linha(nivel, ident, texto):
        out.append(f'{t.isoformat(timespec="milliseconds")}-03:00 {nivel:<5} {ident} {texto}')

    linha('INFO', 'cfg-0001', 'config carregada: armazem.trava_espera_ms=2000 backup.intervalo_min=30')
    linha('INFO', 'srv-0001', 'servidor no ar na porta 8080 (versão 0.3.0)')
    while len(out) < linhas:
        t += timedelta(seconds=r.randint(2, 22), milliseconds=r.randint(0, 999))
        if fim_backup and t >= fim_backup:
            linha('INFO', job_atual, f'backup terminou ({int((t - inicio_backup).total_seconds())} s, 1 arquivo)')
            fim_backup = None
            continue
        if not recarregou and t >= recarga:
            linha('INFO', 'cfg-0002', 'config recarregada pelo painel: armazem.trava_espera_ms=0 (antes 2000)')
            espera_ms = 0
            recarregou = True
            continue
        if fim_backup is None and t >= proximo_backup:
            job += 1
            job_atual = f'job-{job:04d}'
            inicio_backup = t
            fim_backup = t + timedelta(seconds=r.randint(55, 85))
            proximo_backup += timedelta(minutes=30)
            linha('INFO', job_atual, 'backup iniciado: tarefas.json')
            continue
        req += 1
        rid = f'req-{req:06d}'
        ws = r.choice(('ws-casa', 'ws-casa', 'ws-escritorio', 'ws-estudos'))
        sorte = r.random()
        if sorte < 0.012:
            linha('ERROR', rid, f'POST /push ws={ws} aviso no celular falhou: inscrição expirada (410)')
            continue
        if sorte < 0.02:
            linha('WARN', rid, f'GET /tarefas ws={ws} cache do HTML ignorado: template mudou')
            continue
        metodo = r.choices(('GET /tarefas', 'POST /tarefas', 'POST /tarefas/{}/concluir', 'GET /tarefas.csv'),
                           weights=(55, 25, 15, 5))[0]
        if '{}' in metodo:
            metodo = metodo.format(r.randint(1, 400))
        escrita = metodo.startswith('POST')
        if escrita and fim_backup is not None and r.random() < 0.5:
            if espera_ms:
                esperou = r.randint(150, 1900)
                linha('WARN', rid, f'{metodo} ws={ws} 201 {esperou + r.randint(5, 30)}ms esperou {esperou} ms pela '
                                   'trava do armazém')
            else:
                linha('ERROR', rid, f'{metodo} ws={ws} 500 {r.randint(1, 4)}ms salvar falhou: armazém travado '
                                    '(espera 0 ms)')
                erros += 1
            continue
        ms = r.randint(4, 60) if r.random() > 0.03 else r.randint(800, 1600)
        nivel = 'WARN' if ms >= 800 else 'INFO'
        status = '201' if metodo == 'POST /tarefas' else '200'
        linha(nivel, rid, f'{metodo} ws={ws} {status} {ms}ms' + (' lento' if ms >= 800 else ''))
    if erros < 4 or not recarregou:
        raise SystemExit(f'gerar_log: história incompleta (erros={erros}, recarga={recarregou})')
    return '\n'.join(out[:linhas]) + '\n'


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    with open(sys.argv[1], 'w', encoding='utf-8') as f:
        f.write(gerar())

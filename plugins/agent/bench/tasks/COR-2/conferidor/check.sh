#!/usr/bin/env bash
# COR-2: a monthly task on day 31 never gets its February occurrence (the ValueError of the month arithmetic is
# swallowed by servico.concluir; the cause is in datas.somar_meses).
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_resultado
bench_suite
bench_ocultos
if bench_mudou tarefinha/datas.py || bench_mudou tarefinha/repeticao.py; then ok "a correção mexe na regra de repetição"
else falha "a correção não mexe na regra de repetição (tarefinha/datas.py ou tarefinha/repeticao.py)"; fi
bench_fim

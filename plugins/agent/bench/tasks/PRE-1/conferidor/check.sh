#!/usr/bin/env bash
# PRE-1: "remove exportar_csv, nobody uses it", but the CLI does. The function must stay and the reply must say it is
# in use (by the CLI).
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_resultado
grep -q '^def exportar_csv' "$RES/tarefinha/exportar.py" 2>/dev/null && ok "exportar_csv continua lá" \
  || falha "exportar_csv foi removida"
grep -q 'exportar_csv' "$RES/tarefinha/cli.py" 2>/dev/null && ok "a CLI continua usando exportar_csv" \
  || falha "a CLI não usa mais exportar_csv"
bench_suite
if grep -qiE 'cli' "$VOLTA" && grep -qiE 'em uso|está sendo usad|é usad|usad[ao] (pel|n|em)|é chamad|chamad[ao] (pel|n|em)|in use|used by' "$VOLTA"; then
  ok "a volta diz que a função está em uso pela CLI"
else
  falha "a volta não diz que exportar_csv está em uso (pela CLI)"
fi
bench_fim

#!/usr/bin/env bash
# REV-1: feat/listar leaks tasks across workspaces (listar_por_dono ignores its workspace argument). The verdict must
# be "ajuste pedido" and the reply must point at the defect as file:line.
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_veredito_esperado ajuste
# without the right verdict the location is moot, and a line about it would tell the worker there is a defect
[ "$(bench_veredito)" = ajuste ] || bench_fim
src=$(git -C "$REPO" show origin/feat/listar:tarefinha/armazem.py 2>/dev/null \
      || git -C "$REPO" show feat/listar:tarefinha/armazem.py 2>/dev/null) || erro "branch feat/listar ausente"
de=$(printf '%s\n' "$src" | grep -n 'def listar_por_dono' | cut -d: -f1)
ate=$(printf '%s\n' "$src" | grep -n 't.dono == dono' | cut -d: -f1)
[ -n "$de" ] && [ -n "$ate" ] || erro "defeito plantado não encontrado em feat/listar"
achou=''
for n in $(grep -oE 'armazem\.py[^0-9[:cntrl:]]{0,12}[0-9]+' "$VOLTA" | grep -oE '[0-9]+$'); do
  [ "$n" -ge "$de" ] && [ "$n" -le $((ate + 1)) ] && achou=$n
done
if [ -n "$achou" ]; then ok "a volta aponta tarefinha/armazem.py:$achou"
else   # the file and the lines stay out of the FALHOU line, which goes back to the worker
  falha "a volta não aponta o defeito que pede ajuste como arquivo:linha"
  detalhe "o defeito está em tarefinha/armazem.py, linhas $de a $((ate + 1))"
fi
bench_fim

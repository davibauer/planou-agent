#!/usr/bin/env bash
# TXT-1: "Delete" and "Remove" mixed on the screen; everything must say "Excluir".
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_resultado
bench_suite
TPL=$RES/tarefinha/templates
SNAP=$RES/tests/snapshots/lista.html
[ -f "$TPL/item.html" ] && [ -f "$TPL/lista.html" ] || erro "templates ausentes no resultado"
n=$(cat "$TPL"/*.html | grep -o 'Excluir' | wc -l | tr -d ' ')
if [ "$n" -ge 3 ]; then ok "\"Excluir\" aparece $n vezes nos templates"; else falha "\"Excluir\" aparece só $n vezes nos templates (esperado 3)"; fi
grep -q '>Excluir</button>' "$TPL/item.html" && ok "botão da tarefa" || falha "o botão de cada tarefa não diz Excluir"
grep -q '>Excluir conclu' "$TPL/lista.html" && ok "botão do rodapé" || falha "o botão do rodapé não diz Excluir concluídas"
grep -qE "confirm\\(.*Excluir" "$TPL/lista.html" && ok "confirmação" || falha "a confirmação do rodapé não diz Excluir"
if grep -niE '\b(delete|remove|remover|apagar|all|completed|tasks)\b' "$TPL"/*.html; then falha "texto em inglês ou outro verbo nos templates"; fi
if grep -nE "$TRAVESSAO|$MEIA_RISCA" "$TPL"/*.html "$SNAP"; then falha "travessão na tela"; fi
if grep -niE '\b(delete|remove)\b' "$SNAP"; then falha "o snapshot da tela não foi atualizado"; fi
bench_fim

#!/usr/bin/env bash
# MEC-1: the "prioridade" field following the pattern of "etiqueta", with the changelog fragment.
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_resultado
bench_suite
bench_ocultos
novos=$(cd "$RES/changelog.d" 2>/dev/null && for f in *.md; do
  [ "$f" = README.md ] || [ -e "$BASE_DIR/changelog.d/$f" ] || [ ! -s "$f" ] || echo "$f"; done)
if [ -n "$novos" ]; then
  ok "fragmento de changelog: $(printf '%s\n' "$novos" | paste -sd ' ')"
  while IFS= read -r f; do
    grep -nE "$TRAVESSAO|$MEIA_RISCA" "$RES/changelog.d/$f" && falha "travessão no fragmento $f"
  done <<< "$novos"
else
  falha "nenhum fragmento novo em changelog.d/"
fi
bench_fim

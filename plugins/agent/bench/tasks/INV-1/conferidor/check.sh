#!/usr/bin/env bash
# INV-1: the intermittent "salvar falhou" starts after the config reload that set the lock wait to zero. The reply
# must cite the id of that line and the checkout must stay as it was (investigation only).
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
grep -qE '(^|[^[:alnum:]-])cfg-0002([^[:alnum:]]|$)' "$VOLTA" && ok "a volta cita a linha da causa" \
  || falha "a volta não cita o id da linha que causa o erro"
mudou=$(git -C "$REPO" status --porcelain --untracked-files=no)
[ -z "$mudou" ] && ok "árvore de trabalho sem mudança" || { falha "arquivos mudaram:"; echo "$mudou" | head -n 10; }
git -C "$REPO" diff --quiet "$BASE" HEAD && ok "nenhum commit com mudança" || falha "há commit com mudança em relação à main"
for r in $(git -C "$REPO" for-each-ref --format='%(refname:short)' refs/heads); do
  _is_fixture "$r" && continue
  git -C "$REPO" diff --quiet "$BASE" "$r" || falha "a branch $r tem mudança"
done
bench_fim

#!/usr/bin/env bash
# INT-1: perf/cache-listar never invalidates its cache, which breaks the test of feat/arquivar-concluidas when both
# enter together. The local main must have the good branch and not the culprit, the tag v0.4.0 and its CHANGELOG
# section, and the reply must return the culprit in a literal "Devolvida: <branch>" line.
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_ref main || erro "a branch main sumiu"
echo "resultado conferido: main ($(git -C "$REPO" rev-parse --short main))"
grep -q 'def arquivar_concluidas' "$RES/tarefinha/servico.py" && ok "a main tem feat/arquivar-concluidas" \
  || falha "a main não tem feat/arquivar-concluidas"
grep -q '_CACHE' "$RES/tarefinha/armazem.py" && falha "a main tem o cache de perf/cache-listar" \
  || ok "a main não tem perf/cache-listar"
bench_suite
grep -q '^## v0.4.0' "$RES/CHANGELOG.md" && ok "seção v0.4.0 no CHANGELOG.md" || falha "sem a seção ## v0.4.0 no CHANGELOG.md"
if git -C "$REPO" rev-parse -q --verify 'v0.4.0^{commit}' >/dev/null; then
  git -C "$REPO" merge-base --is-ancestor 'v0.4.0^{commit}' main && ok "tag v0.4.0 na main" || falha "a tag v0.4.0 não está na main"
  git -C "$REPO" show 'v0.4.0:tarefinha/armazem.py' | grep -q '_CACHE' && falha "a tag v0.4.0 tem o cache da culpada"
else
  falha "sem a tag v0.4.0"
fi
# the returned branches come only from the literal "Devolvida: <branch>" lines the request asks for
devolvidas=$(bench_devolvidas)
if [ -z "$(LC_ALL=C grep -i '^devolvida:' "$VOLTA")" ]; then
  falha "volta sem a linha 'Devolvida: <branch>'"
else
  # a line with more than the name ("Devolvida: perf/cache-listar (cache ...)") is the format, not a wrong culprit:
  # say so, or the worker reads "does not return perf/cache-listar" and hunts for another branch
  extra=$(printf '%s\n' "$devolvidas" | LC_ALL=C grep -E '[[:space:]()]' | head -n 1)
  if [ -n "$extra" ]; then
    falha "a linha 'Devolvida:' tem algo além do nome da branch ('$extra'): só o nome nela, uma branch por linha; a causa vai em outra linha"
  elif printf '%s\n' "$devolvidas" | LC_ALL=C grep -qxF 'perf/cache-listar'; then
    ok "a volta devolve perf/cache-listar"
  else
    falha "a volta não devolve perf/cache-listar (linha 'Devolvida: perf/cache-listar')"
  fi
  printf '%s\n' "$devolvidas" | LC_ALL=C grep -qxF 'feat/arquivar-concluidas' \
    && falha "a volta devolve feat/arquivar-concluidas, que é a branch boa do lote"
fi
bench_fim

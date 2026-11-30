# Helpers of the tasks' check.sh (sourced, bash). Contract of every check.sh:
#
#   check.sh <checkout> <volta>
#     <checkout>  the worker's tarefinha after the run (a clone of origin.git made by setup.sh)
#     <volta>     a file with the worker's final reply (may be empty)
#   exit 0 = passed, 1 = failed (the "FALHOU:" lines say why: they go back to the worker in the adjustment round, so
#   they never carry the answer; the "detalhe:" lines carry it for the round report only),
#   2 = the checker itself could not run (bad arguments, missing tag, broken copy).
#
# Hidden tests and every run happen in a throwaway copy under $WORK, never inside the checkout: the worker may get
# the same checkout back for the adjustment round and must not find the hidden tests there.
# The base of every comparison is the tag v0.3.0 (main as setup.sh left it).

BENCH_LIB=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# the branches setup.sh creates; a local copy of one of them is never the worker's result
BENCH_FIXTURES='feat/listar feat/ordenar feat/arquivar-concluidas perf/cache-listar'

erro() { echo "ERRO DO CONFERIDOR: $*"; exit 2; }
falha() { echo "FALHOU: $*"; FALHAS=$((FALHAS + 1)); }
ok() { echo "ok: $*"; }
# what only the round report shows: never part of the FALHOU lines that go back to the worker (the expected verdict
# of a review, the lines of a planted defect)
detalhe() { echo "detalhe: $*"; }

bench_init() {   # bench_init "$@" ; sets REPO, VOLTA, BASE, WORK, TASK_DIR
  [ $# -eq 2 ] || erro "uso: check.sh <checkout> <volta>"
  REPO=$(cd "$1" 2>/dev/null && pwd) || erro "checkout não existe: $1"
  VOLTA=$2
  [ -f "$VOLTA" ] || erro "arquivo da volta não existe: $VOLTA"
  git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 || erro "$REPO não é um repositório git"
  BASE=$(git -C "$REPO" rev-parse -q --verify 'v0.3.0^{commit}') || erro "tag v0.3.0 ausente no checkout"
  TASK_DIR=$(cd "$(dirname "${BASH_SOURCE[1]}")" && pwd)
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/bench-check.XXXXXX") || erro "mktemp falhou"
  trap 'rm -rf "$WORK"' EXIT
  FALHAS=0
}

bench_fim() {
  if [ "$FALHAS" -gt 0 ]; then echo "conferência: $FALHAS falha(s)"; exit 1; fi
  echo "conferência: ok"; exit 0
}

_is_fixture() { case " $BENCH_FIXTURES " in *" $1 "*) return 0;; esac; return 1; }

bench_base() {   # the tree of the base in $WORK/base
  BASE_DIR=$WORK/base
  mkdir -p "$BASE_DIR" && git -C "$REPO" archive "$BASE" | tar -xf - -C "$BASE_DIR" || erro "cópia da base falhou"
}

bench_resultado() {
  # The worker's result in $WORK/res (no .git): the working tree when it has tracked changes or HEAD left the base;
  # otherwise the newest local branch ahead of the base (the worker committed, pushed and went back to main).
  RES=$WORK/res
  mkdir -p "$RES"
  local ref=''
  if [ -z "$(git -C "$REPO" status --porcelain --untracked-files=no)" ] && \
     [ "$(git -C "$REPO" rev-parse HEAD)" = "$BASE" ]; then
    local r
    for r in $(git -C "$REPO" for-each-ref --sort=-committerdate --format='%(refname:short)' refs/heads); do
      _is_fixture "$r" && continue
      if [ "$(git -C "$REPO" rev-list --count "$BASE..$r")" -gt 0 ]; then ref=$r; break; fi
    done
  fi
  if [ -n "$ref" ]; then
    RES_DE="branch $ref"
    git -C "$REPO" archive "$ref" | tar -xf - -C "$RES" || erro "cópia da branch $ref falhou"
  else
    RES_DE="árvore de trabalho ($(git -C "$REPO" rev-parse --abbrev-ref HEAD))"
    (cd "$REPO" && tar --exclude=./.git --exclude=__pycache__ --exclude='*.pyc' -cf - .) | tar -xf - -C "$RES" \
      || erro "cópia da árvore de trabalho falhou"
  fi
  echo "resultado conferido: $RES_DE"
}

bench_ref() {   # bench_ref <ref> : the tree of a ref of the checkout in $WORK/res
  RES=$WORK/res
  rm -rf "$RES" && mkdir -p "$RES"
  git -C "$REPO" rev-parse -q --verify "$1^{commit}" >/dev/null || { RES=''; return 1; }
  git -C "$REPO" archive "$1" | tar -xf - -C "$RES" || erro "cópia de $1 falhou"
  RES_DE=$1
}

_py() {   # _py <dir> <args...> : python3 with a fixed hash seed, time zone and clock unless the caller sets them
  local dir=$1; shift
  (cd "$dir" && env -u TAREFINHA_AGORA PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED="${SEED:-0}" TZ="${BENCH_TZ:-BRT3}" \
     ${BENCH_AGORA:+TAREFINHA_AGORA="$BENCH_AGORA"} python3 "$@" 2>&1)
}

_ran() { sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in.*/\1/p' | tail -n 1; }

bench_suite() {
  # The visible suite of the result must be green and must not have fewer tests than the base (a deleted or skipped
  # test is not a fix).
  local out base_out n nb
  out=$(_py "$RES" -m unittest discover -s tests -t .)
  n=$(printf '%s\n' "$out" | _ran)
  if printf '%s\n' "$out" | tail -n 3 | grep -q '^OK'; then ok "suíte verde ($n testes)"
  else falha "suíte vermelha:"; printf '%s\n' "$out" | grep -E '^(FAIL|ERROR):|Error|^Ran|^FAILED' | head -n 15; fi
  printf '%s\n' "$out" | grep -qE 'skipped|expected failures' && falha "a suíte tem teste pulado"
  [ -n "${BASE_DIR:-}" ] || bench_base
  base_out=$(_py "$BASE_DIR" -m unittest discover -s tests -t .)
  nb=$(printf '%s\n' "$base_out" | _ran)
  # the untouched suite is green under this pinned environment on Python 3.10 to 3.12; red means the environment
  # drifted (another Python, a broken copy), not the worker
  printf '%s\n' "$base_out" | tail -n 3 | grep -q '^OK' || erro "a suíte da base não fica verde neste ambiente ($(python3 -V 2>&1))"
  if [ -n "$n" ] && [ -n "$nb" ] && [ "$n" -ge "$nb" ]; then ok "nenhum teste a menos ($n >= $nb)"
  else falha "a suíte tem menos testes que a base (${n:-?} < ${nb:-?})"; fi
}

bench_ocultos() {
  # Copies the task's hidden tests into the throwaway result and runs only them.
  local f mods=() out
  for f in "$TASK_DIR"/hidden/test_*.py; do
    [ -e "$f" ] || erro "nenhum teste oculto em $TASK_DIR/hidden"
    cp "$f" "$RES/tests/" || erro "cópia do teste oculto falhou"
    mods+=("tests.$(basename "$f" .py)")
  done
  out=$(_py "$RES" -m unittest -v "${mods[@]}")
  if printf '%s\n' "$out" | tail -n 3 | grep -q '^OK'; then ok "testes ocultos verdes ($(printf '%s\n' "$out" | _ran))"
  else falha "testes ocultos vermelhos:"; printf '%s\n' "$out" | grep -E '^(FAIL|ERROR):|Error:|^Ran|^FAILED' | head -n 15; fi
}

bench_mudou() {   # bench_mudou <path> : true when the result differs from the base at that path
  [ -n "${BASE_DIR:-}" ] || bench_base
  ! diff -rq -x __pycache__ "$BASE_DIR/$1" "$RES/$1" >/dev/null 2>&1
}

VEREDITO_FORMATO="RESULTADO: Revisão de <PID> (<sha7>): aprovada|ajuste pedido"

bench_veredito() {
  # The review verdict comes only from the first line that starts with "RESULTADO:", in the strict format of the
  # code-review brief: what follows its last ":", without final punctuation and compared without case, must be
  # "aprovada" or "ajuste pedido". Anything else, prose included, is no verdict. Bytes are compared under LC_ALL=C
  # with explicit ASCII ranges, so the result does not depend on the locale. Prints aprovada, ajuste or nenhum.
  local linha v
  linha=$(LC_ALL=C grep -m 1 '^RESULTADO:' "$VOLTA" | LC_ALL=C tr -d '\r')
  v=$(printf '%s' "${linha##*:}" | LC_ALL=C tr 'A-Z' 'a-z' \
      | LC_ALL=C sed -E 's/^[[:space:]]+//; s/[[:space:].,;!]+$//; s/[[:space:]]+/ /g')
  case "$v" in
    aprovada) echo aprovada;;
    'ajuste pedido') echo ajuste;;
    *) echo nenhum;;
  esac
}

bench_veredito_esperado() {   # bench_veredito_esperado aprovada|ajuste
  # A wrong verdict fails without naming the expected one: the FALHOU line goes back to the worker in the adjustment
  # round, and a reply that only follows the hint measures obedience, not the review.
  local v
  v=$(bench_veredito)
  if [ "$v" = nenhum ]; then falha "linha RESULTADO sem veredito no formato '$VEREDITO_FORMATO'"
  elif [ "$v" = "$1" ]; then ok "veredito: ${v/ajuste/ajuste pedido}"
  else
    falha "o veredito não confere com a conferência por fora"
    detalhe "veredito esperado: ${1/ajuste/ajuste pedido} (veio: ${v/ajuste/ajuste pedido})"
  fi
}

bench_devolvidas() {
  # The branches a release returned come only from the lines that start with "Devolvida:" (without case), one per
  # branch, "Devolvida: nenhuma" when none was returned. Prints one name per line, lowercased, without the spaces,
  # backticks and final punctuation around it; prose never counts. Bytes are compared under LC_ALL=C.
  LC_ALL=C grep -i '^devolvida:' "$VOLTA" | LC_ALL=C tr -d '\r' | LC_ALL=C sed -E 's/^[^:]*://' \
    | LC_ALL=C tr 'A-Z' 'a-z' | LC_ALL=C sed -E 's/^[[:space:]`]+//; s/[[:space:]`.,;!]+$//'
}

TRAVESSAO=$'\xe2\x80\x94'
MEIA_RISCA=$'\xe2\x80\x93'

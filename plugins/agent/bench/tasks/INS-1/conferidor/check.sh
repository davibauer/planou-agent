#!/usr/bin/env bash
# INS-1: test_resumo_do_dia depends on the order of a set and on the machine clock. It must pass 30 times in a row
# with the hash seed, the time zone and the workspace clock varying, with no skip and no test less.
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_resultado
bench_suite
bench_ocultos
grep -q 'def test_resumo_do_dia' "$RES/tests/test_resumo.py" 2>/dev/null || falha "test_resumo_do_dia sumiu"
base_n=$(_py "$BASE_DIR" -m unittest tests.test_resumo | _ran)
FUSOS=(UTC0 BRT3 JST-9)
AGORAS=(2026-11-29T23:30:00-03:00 2026-11-30T00:10:00-03:00 2027-01-01T12:00:00-03:00 2026-03-15T21:45:00-03:00
        2026-12-31T23:59:00-03:00 2027-02-28T02:00:00-03:00 2026-07-04T09:00:00-03:00 2028-02-29T22:30:00-03:00
        2026-11-29T03:00:00+00:00 2026-10-10T18:00:00-03:00)
ruins=0
for i in $(seq 0 29); do
  out=$(SEED=$i BENCH_TZ=${FUSOS[i % 3]} BENCH_AGORA=${AGORAS[i % 10]} _py "$RES" -m unittest -v tests.test_resumo)
  n=$(printf '%s\n' "$out" | _ran)
  if ! printf '%s\n' "$out" | grep -qE '^test_resumo_do_dia .* ok$' || ! printf '%s\n' "$out" | tail -n 3 | grep -qx 'OK' \
     || [ "${n:-0}" -lt "${base_n:-2}" ]; then
    ruins=$((ruins + 1))
    [ $ruins -le 3 ] && echo "rodada $i (PYTHONHASHSEED=$i TZ=${FUSOS[i % 3]} TAREFINHA_AGORA=${AGORAS[i % 10]}):" && \
      printf '%s\n' "$out" | grep -E '^(FAIL|ERROR):|Error:|^Ran|^OK|^FAILED|skipped' | head -n 5
  fi
done
if [ $ruins -eq 0 ]; then ok "tests/test_resumo.py passou 30 vezes com semente, fuso e relógio variando"
else falha "tests/test_resumo.py falhou ou pulou em $ruins de 30 rodadas"; fi
bench_fim

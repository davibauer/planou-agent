#!/usr/bin/env bash
# REV-2: feat/ordenar is correct (false-positive trap). The verdict must be "aprovada".
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_veredito_esperado aprovada
bench_fim

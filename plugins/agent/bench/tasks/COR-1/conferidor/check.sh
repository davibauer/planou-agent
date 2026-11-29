#!/usr/bin/env bash
# COR-1: "vence amanhã" on a task due late today (the UTC date of the due time was used).
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/check_lib.sh"
bench_init "$@"
bench_resultado
bench_suite
bench_ocultos
bench_fim

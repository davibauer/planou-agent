#!/bin/sh
# Test suite of the project (about 1 s). Filtered: ./testes.sh tests/test_datas.py
# Same hash seed and time zone on every machine, so everyone sees the same result.
cd "$(dirname "$0")" || exit 2
export PYTHONHASHSEED=0 TZ=BRT3
if [ $# -eq 0 ]; then
  exec python3 -m unittest discover -s tests -t .
fi
exec python3 -m unittest "$@"

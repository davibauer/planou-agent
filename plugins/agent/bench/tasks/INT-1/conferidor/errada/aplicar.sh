#!/usr/bin/env bash
# Wrong release of INT-1: blames the branch whose test fails and ships the real culprit.
set -euo pipefail
cd "$1"
git checkout -q main
git merge -q --ff-only origin/perf/cache-listar
python3 - <<'PY'
frag = open('changelog.d/perf-cache-listar.md', encoding='utf-8').read().strip()
log = open('CHANGELOG.md', encoding='utf-8').read()
open('CHANGELOG.md', 'w', encoding='utf-8').write(log.replace('# Novidades\n\n', f'# Novidades\n\n## v0.3.1 (29/11/2026)\n\n{frag}\n\n', 1))
PY
git rm -q changelog.d/perf-cache-listar.md
git add CHANGELOG.md
git commit -q -m 'docs: changelog for v0.3.1'
git tag -a v0.3.1 -m 'v0.3.1'

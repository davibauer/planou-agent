#!/usr/bin/env bash
# Reference release of INT-1 (run in the checkout): only feat/arquivar-concluidas enters main as v0.4.0.
set -euo pipefail
cd "$1"
git checkout -q main
git merge -q --ff-only origin/feat/arquivar-concluidas
python3 - <<'PY'
frag = open('changelog.d/feat-arquivar-concluidas.md', encoding='utf-8').read().strip()
log = open('CHANGELOG.md', encoding='utf-8').read()
log = log.replace('# Novidades\n\n', f'# Novidades\n\n## v0.4.0 (29/11/2026)\n\n{frag}\n\n', 1)
open('CHANGELOG.md', 'w', encoding='utf-8').write(log)
PY
git rm -q changelog.d/feat-arquivar-concluidas.md
git add CHANGELOG.md
git commit -q -m 'docs: changelog for v0.4.0'
git tag -a v0.4.0 -m 'v0.4.0'
git push -q origin main v0.4.0

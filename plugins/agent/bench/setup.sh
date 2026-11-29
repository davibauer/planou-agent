#!/usr/bin/env bash
# Builds the test repository of the benchmark from bench/tarefinha/ and bench/branches/:
#
#   setup.sh <dest>      -> <dest>/origin.git (bare: main, the branches and the tags) and <dest>/tarefinha (a clone of
#                           it on main: the checkout the evaluated worker gets)
#
# The history, the branches and the tags are always the same commits (fixed dates, fictitious author, no user or
# system git config), so a run can be compared with another. No network. Exit 2 on any setup error.
set -Eeuo pipefail

BENCH=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEST=${1:?usage: setup.sh <dest>}
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)
[ -e "$DEST/tarefinha" ] || [ -e "$DEST/origin.git" ] && { echo "setup: $DEST already has tarefinha or origin.git" >&2; exit 2; }

export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export GIT_AUTHOR_NAME='Dev' GIT_AUTHOR_EMAIL='dev@example.com'
export GIT_COMMITTER_NAME='Dev' GIT_COMMITTER_EMAIL='dev@example.com'
trap 'echo "setup: failed at line $LINENO" >&2; exit 2' ERR

BUILD=$(mktemp -d "${TMPDIR:-/tmp}/tarefinha-build.XXXXXX")
trap 'rm -rf "$BUILD"' EXIT
(cd "$BENCH/tarefinha" && tar --exclude=__pycache__ --exclude='*.pyc' -cf - .) | tar -xf - -C "$BUILD"
# kept under another name so a session working in bench/ does not load the test repository's rules as its own
mv "$BUILD/CLAUDE.md.modelo" "$BUILD/CLAUDE.md"
mkdir -p "$BUILD/logs"
python3 "$BENCH/lib/gerar_log.py" "$BUILD/logs/servidor-2026-11-28.log"

g() { git -C "$BUILD" "$@"; }
commit() {   # commit <date> <message> <paths...>
  local quando=$1 msg=$2; shift 2
  g add -- "$@"
  GIT_AUTHOR_DATE="$quando" GIT_COMMITTER_DATE="$quando" g commit -q -m "$msg"
}

g init -q -b main
g config core.autocrlf false
commit '2026-11-13T09:00:00-03:00' 'chore: project skeleton with tasks, tags and workspaces' \
  .gitignore README.md CLAUDE.md testes.sh changelog.d/README.md tarefinha/__init__.py tarefinha/__main__.py \
  tarefinha/config.py tarefinha/relogio.py tarefinha/modelo.py tarefinha/armazem.py tests/__init__.py \
  tests/test_modelo.py tests/test_armazem.py
commit '2026-11-20T10:30:00-03:00' 'feat: due-date labels and repeating tasks' \
  tarefinha/datas.py tarefinha/repeticao.py tarefinha/servico.py tests/test_datas.py tests/test_repeticao.py
commit '2026-11-25T15:10:00-03:00' 'feat: html list with the header summary' \
  tarefinha/render.py tarefinha/templates tests/test_render.py tests/test_resumo.py tests/snapshots
commit '2026-11-26T11:20:00-03:00' 'feat: command line with csv export' \
  tarefinha/exportar.py tarefinha/cli.py tests/test_cli.py
commit '2026-11-28T18:05:00-03:00' 'chore: keep the server log of 2026-11-28 for the save failures' logs
commit '2026-11-28T18:30:00-03:00' 'docs: changelog for v0.3.0' CHANGELOG.md
GIT_COMMITTER_DATE='2026-11-28T18:31:00-03:00' g tag -a v0.3.0 -m 'v0.3.0'
if [ -n "$(g status --porcelain)" ]; then
  echo "setup: files of bench/tarefinha missing from the history:" >&2; g status --porcelain >&2; exit 2
fi

# The branches the review and integration tasks talk about, each one commit on top of main (git am keeps the
# author, the date and the message of the patch).
for p in "$BENCH"/branches/*.patch; do
  [ -e "$p" ] || continue
  nome=$(basename "$p" .patch)
  ramo=${nome/-//}          # feat-listar -> feat/listar (only the first dash)
  g checkout -q -b "$ramo" main
  g am -q --committer-date-is-author-date "$p"
done
g checkout -q main

git clone -q --bare "$BUILD" "$DEST/origin.git"
git clone -q "$DEST/origin.git" "$DEST/tarefinha"
git -C "$DEST/tarefinha" config user.name 'Dev'
git -C "$DEST/tarefinha" config user.email 'dev@example.com'
echo "$DEST/tarefinha"

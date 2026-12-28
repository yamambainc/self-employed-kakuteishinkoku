#!/bin/sh
# CI に入れていない長い検査を、手元で実行する。別の場所に写して、別の名前の環境で動かすので、今の帳簿には触らない。
# 復元、マイグレーション、API の入出力を変えたときに使う。8080 番のポートを使うので、ツールを止めてから実行する。
set -eu
cd "$(dirname "$0")/.."
if curl -s -o /dev/null http://127.0.0.1:8080; then
  echo "8080 番のポートが使われています。docker compose down で止めてから実行してください" >&2
  exit 1
fi

echo "作った入力で確かめるテストを、全部の数で実行する"
TESTS=full uv run pytest -n auto

echo "commit した内容で、復元の検査を実行する"
work=$(mktemp -d)
export COMPOSE_PROJECT_NAME=kakuteishinkoku-check
git clone -q . "$work/tool"
trap 'cd "$work/tool" && docker compose down --volumes --rmi local; rm -rf "$work"' EXIT
cd "$work/tool"
touch .disposable
./setup.sh
docker compose up --build --wait --wait-timeout 120
npm --prefix web ci
(cd web && npx playwright install --only-shell chromium)
npm --prefix web run e2e -- closing.spec.ts
npm --prefix web run e2e -- filing.spec.ts
scripts/check-restore.sh
TESTS=full scripts/check-zip-restore.sh
docker compose up --wait --wait-timeout 120
npm --prefix web run e2e -- books.spec.ts
TESTS=full scripts/check-persistence.sh
TESTS=full scripts/check-export.sh

[ -n "${VERSITYGW:-}" ] || echo "注意: VERSITYGW が無いので、実物の保管場所を使うテストは飛ばしました"

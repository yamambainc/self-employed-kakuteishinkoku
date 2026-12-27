#!/bin/sh
# バックアップから復元する。使い方: ./restore.sh <バックアップの名前>
set -eu
cd "$(dirname "$0")"

if [ $# -ne 1 ]; then
  docker compose run --rm --no-deps books python -m books.restore
  exit 2
fi

printf '今の帳簿を %s の内容に置き換えます。続けますか [y/N] ' "$1"
read -r answer
[ "$answer" = y ] || { echo "中止しました"; exit 1; }

docker compose up -d objectstore
docker compose stop books
status=0
docker compose run --rm books python -m books.restore "$1" || status=$?
docker compose up -d books
exit "$status"

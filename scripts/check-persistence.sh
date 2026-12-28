#!/bin/sh
# 起動し直しても、復元しても、帳簿と証憑が同じであることを確かめる。
# 画面のテスト（npm --prefix web run e2e）の後に実行する。帳簿を消すので、CI か check-full.sh で使う。
set -eu
cd "$(dirname "$0")/.."
. scripts/disposable.sh
api=http://127.0.0.1:8080/api/books/v1

fetch() { curl -fsS "$api/$1"; }

state() {
  fetch 'journal-entries?limit=200'
  fetch 'transactions?limit=200'
  fetch 'import-sources'
  documents=$(fetch 'documents?limit=200')
  echo "$documents"
  for id in $(echo "$documents" | jq -r '.items[].id') \
    $(fetch 'imports?limit=200' | jq -r '.items[].document_id'); do
    fetch "documents/$id/content" | sha256sum
  done
}

same() {
  [ "$(state)" = "$before" ] || { echo "NG: $1、内容が変わりました" >&2; exit 1; }
  [ "$(fetch health | jq '.problems | length')" = 0 ] || { echo "NG: データの検査" >&2; exit 1; }
  echo "OK: $1、内容が同じ"
}

restore() {
  yes y | ./restore.sh "$1"
  docker compose up --wait --wait-timeout 60
}

before=$(state)
[ "$(echo "$before" | grep -c '  -$')" -ge 3 ] || { echo "NG: 確かめる証憑がありません" >&2; exit 1; }

docker compose down
docker compose up --wait --wait-timeout 60
same "コンテナを作り直しても"

# ここから先は、同じ復元の処理を check-zip-restore.sh が通すので、check-full.sh だけで確かめる
[ "${TESTS:-}" = full ] || exit 0

name=$(fetch backups | jq -r '[.items[] | select(.has_objects)][0].name')
curl -fsS -o /dev/null -H 'Content-Type: application/json' -H 'Idempotency-Key: after-backup-1' \
  -d '{"entry_date":"2026-06-01","lines":[{"side":"DEBIT","account_code":"supplies","amount":1},{"side":"CREDIT","account_code":"cash","amount":1}]}' \
  "$api/journal-entries"
[ "$(state)" != "$before" ] || { echo "NG: 仕訳を足せていません" >&2; exit 1; }

docker compose down --volumes
docker compose up --wait --wait-timeout 60
[ "$(fetch fiscal-years | jq '.items | length')" = 0 ] || { echo "NG: 消えていません" >&2; exit 1; }
restore "$name"
same "ボリュームを失っても、バックアップから戻すと"

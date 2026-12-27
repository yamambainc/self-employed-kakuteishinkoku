#!/bin/sh
# 片方のサービスを止めたとき、もう片方がそのまま使えることを確かめる。帳簿を消すので、CI だけで使う。
set -eu
cd "$(dirname "$0")/.."
[ "${CI:-}" = true ] || { echo "帳簿を消すので、CI だけで実行してください" >&2; exit 1; }
base=http://127.0.0.1:8080/api

expect() {
  got=$(curl -s -o /dev/null -w '%{http_code}' "$base/$2")
  [ "$got" = "$1" ] || { echo "NG: $2 は $got でした（期待は $1）" >&2; exit 1; }
  echo "OK: $1 $2"
}

echo "決算サービスだけで動かす"
docker compose down
docker compose up --wait --wait-timeout 60 gateway books objectstore
expect 200 books/v1/health
expect 502 filing/v1/health

echo "決算サービスを止める"
docker compose up --wait --wait-timeout 60
curl -fsS -o /dev/null -H 'Content-Type: application/json' -H 'Idempotency-Key: separation-1' \
  -d '{"year":2026}' "$base/filing/v1/filing-years"
docker compose stop books
expect 502 books/v1/health
expect 200 filing/v1/health
status=$(curl -fsS "$base/filing/v1/filing-years/2026/closing-status" | jq -r .status)
[ "$status" = UNKNOWN ] || { echo "NG: 照合の結果が $status でした" >&2; exit 1; }
echo "OK: 照合は「確認できない」"

docker compose down --volumes
rm -rf backup/2*
docker compose up --wait --wait-timeout 60

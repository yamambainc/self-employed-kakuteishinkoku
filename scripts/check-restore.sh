#!/bin/sh
# 決算と申告を、別々にも一緒にも戻せることと、ずれが照合で分かることを確かめる。
# 画面のテスト（filing.spec.ts）の後に実行する。帳簿を消すので、CI だけで使う。
set -eu
cd "$(dirname "$0")/.."
[ "${CI:-}" = true ] || { echo "帳簿を消すので、CI だけで実行してください" >&2; exit 1; }
api=http://127.0.0.1:8080/api

fetch() { curl -fsS "$api/$1"; }
post() {
  curl -fsS -H 'Content-Type: application/json' -H "Idempotency-Key: $1" -d "$3" "$api/$2"
}
expect() { [ "$2" = "$3" ] || { echo "NG: $1 は $2 でした（期待は $3）" >&2; exit 1; }; echo "OK: $1 は $2"; }
status() { fetch filing/v1/filing-years/2026/closing-status | jq -r .status; }
state() {
  fetch filing/v1/filing-years
  fetch filing/v1/filing-years/2026/filing-inputs
  fetch filing/v1/filing-years/2026/calculation
  for report in blue-return income-tax-return; do
    fetch "filing/v1/filing-years/2026/reports/$report.pdf" | sha256sum
  done
}

restore() {
  yes y | ./restore.sh "$@"
  docker compose up --wait --wait-timeout 60
}
lose() {
  docker compose down --volumes
  docker compose up --wait --wait-timeout 60
}
same() {
  expect "$1の照合の結果" "$(status)" UP_TO_DATE
  [ "$(state)" = "$before" ] || { echo "NG: $1、申告の内容が変わりました" >&2; exit 1; }
  echo "OK: $1、申告の内容と書類が同じ"
}

expect "照合の結果" "$(status)" UP_TO_DATE
before=$(state)
# 締めと確定の直後の自動のバックアップだけを使う。決算と申告は、別々に取ったもの
latest() { fetch "$1/v1/backups" | jq -r '[.items[] | select(.has_objects)][0].name'; }
books=$(latest books)
filing=$(latest filing)
[ ! -e "backup/$filing/books" ] || { echo "NG: 申告の確定で、決算のバックアップも取っています" >&2; exit 1; }

lose
restore "$filing" filing
expect "申告だけを戻したときの照合の結果" "$(status)" NOT_FOUND
restore "$books" books
same "決算も戻すと"

# 1 回の操作で取った、同じ名前の 2 つを戻す
name=$(post both-1 books/v1/backups '{}' | jq -r .name)
post both-2 filing/v1/backups "{\"name\":\"$name\"}" > /dev/null
lose
if echo n | ./restore.sh "$name"; then
  echo "NG: 断ったのに、戻しました" >&2
  exit 1
fi
expect "断った後の年分の数" "$(fetch filing/v1/filing-years | jq '.items | length')" 0
restore "$name"
same "両方を戻すと"

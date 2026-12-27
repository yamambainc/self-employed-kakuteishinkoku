#!/bin/sh
# 決算と申告の組のバックアップから戻すと、取り込んだ決算と書類が元どおりになることを確かめる。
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

expect "照合の結果" "$(status)" UP_TO_DATE
before=$(state)
# 申告を先に、決算を後に取る
name=$(post pair-backup-1 filing/v1/backups '{}' | jq -r .name)
post pair-backup-2 books/v1/backups "{\"name\":\"$name\"}" > /dev/null

docker compose down --volumes
docker compose up --wait --wait-timeout 60
yes y | ./restore.sh "$name"
docker compose up --wait --wait-timeout 60
expect "戻した後の照合の結果" "$(status)" UP_TO_DATE
[ "$(state)" = "$before" ] || { echo "NG: 戻すと、申告の内容が変わりました" >&2; exit 1; }
echo "OK: 戻しても、申告の内容と書類が同じ"

# 決算だけが古い状態では、確かめてから続ける。断れば何も変えない
rm -rf "backup/$name/books"
docker compose stop books
docker compose run --rm --no-deps books python -c "import os; os.remove('/data/books.sqlite')"
docker compose up --wait --wait-timeout 60
expect "決算が無いときの照合の結果" "$(status)" NOT_FOUND
post pair-backup-3 books/v1/backups "{\"name\":\"$name\"}" > /dev/null
if echo n | ./restore.sh "$name"; then
  echo "NG: 組が合わないのに、確かめずに戻しました" >&2
  exit 1
fi
echo "OK: 組が合わないことを示し、断ると止まる"

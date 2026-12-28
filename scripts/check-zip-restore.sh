#!/bin/sh
# ダウンロードした ZIP だけから、ボリュームも backup フォルダも無い環境に戻せることを確かめる。
# 申告の画面のテスト（filing.spec.ts）の後に実行する。帳簿を消すので、CI だけで使う。
# TESTS=full（scripts/check-full.sh）では、片方だけの ZIP からも戻す。
set -eu
cd "$(dirname "$0")/.."
[ "${CI:-}" = true ] || { echo "帳簿を消すので、CI だけで実行してください" >&2; exit 1; }
api=http://127.0.0.1:8080/api
work=$(mktemp -d)

fetch() { curl -fsS "$api/$1"; }
expect() { [ "$2" = "$3" ] || { echo "NG: $1 は $2 でした（期待は $3）" >&2; exit 1; }; echo "OK: $1 は $2"; }
status() { fetch filing/v1/filing-years/2026/closing-status | jq -r .status; }
state() {
  fetch 'books/v1/journal-entries?limit=200'
  fetch 'books/v1/documents?limit=200'
  fetch books/v1/fiscal-years/2026/snapshots
  filing_state
}
filing_state() {
  fetch filing/v1/filing-years
  fetch filing/v1/filing-years/2026/filing-inputs
  fetch filing/v1/filing-years/2026/calculation
  fetch filing/v1/filing-years/2026/reports
}
download() {
  id=$(curl -fsS -H 'Content-Type: application/json' -d "$1" "$api/export/v1/exports" | jq -r .id)
  curl -fsS -o "$work/$2" "$api/export/v1/exports/$id/download"
}
# 新しいパソコンと同じ状態にする
lose() {
  docker compose down --volumes
  rm -rf backup
}
restore() {
  # 端末のある場所からの相対パスでも読める
  (cd "$work" && yes y | "$OLDPWD/restore.sh" "$@")
  docker compose up --wait --wait-timeout 60
}

before=$(state)
filing_before=$(filing_state)
download '{}' '架空の 控え.zip'
download '{"services":["filing"]}' filing.zip

./restore.sh --check "$work/架空の 控え.zip"
result=$(./restore.sh --check "$work/filing.zip")
expect "片方だけの ZIP の検査" "$(echo "$result" | grep -c '入っていません')" 1

echo "途中で切れた ZIP は、使わない"
head -c 100000 "$work/架空の 控え.zip" > "$work/cut.zip"
if ./restore.sh --check "$work/cut.zip"; then echo "NG: 検査に通りました" >&2; exit 1; fi
if yes y | ./restore.sh "$work/cut.zip"; then echo "NG: 戻しました" >&2; exit 1; fi
[ "$(state)" = "$before" ] || { echo "NG: 今のデータが変わりました" >&2; exit 1; }

if [ "${TESTS:-}" = full ]; then
  lose
  restore '架空の 控え.zip'
  [ "$(state)" = "$before" ] || { echo "NG: ZIP から戻すと、内容が変わりました" >&2; exit 1; }
  echo "OK: ZIP から戻すと、内容が同じ"
  expect "照合の結果" "$(status)" UP_TO_DATE
  expect "決算のデータの検査" "$(fetch books/v1/health | jq '.problems | length')" 0
  expect "申告のデータの検査" "$(fetch filing/v1/health | jq '.problems | length')" 0

  lose
  restore filing.zip
  [ "$(filing_state)" = "$filing_before" ] || { echo "NG: 申告だけを戻すと、内容が変わりました" >&2; exit 1; }
  echo "OK: 申告だけの ZIP から戻すと、申告の内容が同じ"
  expect "申告だけを戻したときの照合の結果" "$(status)" NOT_FOUND
  restore '架空の 控え.zip' books
  [ "$(state)" = "$before" ] || { echo "NG: 決算も戻すと、内容が変わりました" >&2; exit 1; }
  echo "OK: 決算も戻すと、内容が同じ"
fi

echo "イメージも無い新しいパソコンで、README の手順をそのまま実行する"
repository=$PWD
docker compose down --volumes --rmi local
rm -rf backup
[ -z "$(docker images -q "${COMPOSE_PROJECT_NAME:-kakuteishinkoku}-books")" ] || { echo "NG: イメージが残っています" >&2; exit 1; }
git clone -q "$repository" "$work/new"
cd "$work/new"
./setup.sh
yes y | ./restore.sh "$work/架空の 控え.zip"
docker compose up --build -d
docker compose up --wait --wait-timeout 60
[ "$(state)" = "$before" ] || { echo "NG: 新しいパソコンに戻すと、内容が変わりました" >&2; exit 1; }
echo "OK: 新しいパソコンに戻すと、内容が同じ"
docker compose down --volumes
cd "$repository"
mkdir -p backup
rm -rf "$work"

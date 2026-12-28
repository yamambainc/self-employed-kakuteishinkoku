#!/bin/sh
# バックアップか、ダウンロードした ZIP から復元する。
# 使い方: ./restore.sh <バックアップの名前か ZIP> [books|filing]
#         ./restore.sh --check <ZIP>
#
# サービスを省くと、入っているサービスをすべて戻す。すべての検査に通るまで、今のデータは変えない。
set -eu
from=$PWD
cd "$(dirname "$0")"

zip=
run() {
  service=$1
  shift
  # 確認への答えを、コンテナに読ませない
  docker compose run --rm --no-deps -T ${zip:+-v "$zip:/import.zip:ro"} "$service" \
    python -m "$service.restore" "$@" < /dev/null
}

# イメージが無ければ、ここで作る。作る間の記録が、後のコマンドの出力に混ざらないようにする
prepare() {
  echo "準備しています。イメージが無ければ作るので、初めては時間がかかります" >&2
  for service in "$@"; do
    docker compose run --rm --no-deps -T "$service" true < /dev/null >&2
  done
}

label() {
  case $1 in books) echo "決算（books）" ;; filing) echo "申告（filing）" ;; esac
}

usage() {
  echo "使い方: ./restore.sh <バックアップの名前か ZIP> [books|filing]" >&2
  echo "        ./restore.sh --check <ZIP>" >&2
}

# ZIP の絶対パスを zip に入れる
find_zip() {
  case $1 in /*) zip=$1 ;; *) zip=$from/$1 ;; esac
  [ -f "$zip" ] || { echo "ZIP がありません: $1" >&2; exit 1; }
  case $zip in
    *:*) echo "ZIP のパスに : があると読めません。別の場所に写してください" >&2; exit 1 ;;
  esac
}

if [ ! -f .env ] && [ -z "${S3_ACCESS_KEY:-}" ]; then
  echo "先に ./setup.sh を実行してください" >&2
  exit 1
fi
# Docker に作らせると、書き込めない利用者のものになる
mkdir -p backup

if [ "${1:-}" = --check ] && [ $# -eq 2 ]; then
  find_zip "$2"
  prepare books filing
  included=
  for service in books filing; do
    status=0
    run "$service" zip-check /import.zip || status=$?
    case $status in
      0) included=1; echo "$(label "$service")の分は、復元に使えます" ;;
      3) echo "$(label "$service")の分は、入っていません" ;;
      *) echo "$(label "$service")の分は、復元に使えません" >&2; exit 1 ;;
    esac
  done
  [ -n "$included" ] || exit 1
  exit 0
fi

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  usage
  for service in books filing; do
    echo "$(label $service)のバックアップ" >&2
    run "$service" list >&2
  done
  exit 2
fi
case ${2:-} in
  "" | books | filing) ;;
  *) echo "サービスは、books か filing にしてください" >&2; exit 2 ;;
esac

name=$1
case $1 in
  *.zip | *.ZIP)
    find_zip "$1"
    echo "ZIP を確かめて、backup フォルダに展開しています"
    # shellcheck disable=SC2086
    prepare ${2:-books filing}
    name=
    for service in ${2:-books filing}; do
      status=0
      found=$(run "$service" zip-load /import.zip) || status=$?
      case $status in
        0)
          case $found in
            *[!0-9a-z-]* | "") echo "展開したバックアップの名前を読めませんでした" >&2; exit 1 ;;
          esac
          name=$found
          ;;
        3) echo "$(label "$service")の分は、この ZIP に入っていません" >&2 ;;
        *) echo "$(label "$service")の分を、復元に使えません" >&2; exit 1 ;;
      esac
    done
    [ -n "$name" ] || exit 1
    echo "backup/$name に展開しました"
    zip=
    ;;
  *[!0-9a-z-]* | "") echo "バックアップの名前が正しくありません" >&2; exit 2 ;;
esac

services=
for service in ${2:-books filing}; do
  [ -d "backup/$name/$service" ] && services="$services $service"
done
[ -n "$services" ] || { echo "バックアップがありません" >&2; exit 1; }

for service in $services; do
  run "$service" check "$name"
done

echo "次のデータを、$name の内容に置き換えます"
for service in $services; do
  echo "  $(label "$service")"
done
echo "決算と申告が合わなくなったときは、申告の画面の「1 決算」で、照合の結果と直し方が分かります"
printf '続けますか [y/N] '
read -r answer
[ "$answer" = y ] || { echo "中止しました。今のデータは変えていません"; exit 1; }

docker compose up -d objectstore
# サービスは独立しているので、1 つずつ戻す。片方に失敗しても、もう片方は戻す
status=0
for service in $services; do
  # 止められなければ、使っている途中のデータベースを書き換えないように、戻さない
  if ! docker compose stop "$service" || ! run "$service" restore "$name"; then
    status=1
    echo "$(label "$service")は、戻せませんでした" >&2
  fi
  if ! docker compose up -d "$service"; then
    status=1
    echo "$(label "$service")を起動できませんでした。docker compose up -d で起動してください" >&2
  fi
done
exit "$status"

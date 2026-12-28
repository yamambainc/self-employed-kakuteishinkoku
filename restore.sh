#!/bin/sh
# バックアップから復元する。使い方: ./restore.sh <バックアップの名前> [books|filing]
#
# サービスを省くと、そのバックアップにあるサービスをすべて戻す。すべての検査に通るまで、今のデータは変えない。
set -eu
cd "$(dirname "$0")"

run() {
  service=$1
  shift
  # 確認への答えを、コンテナに読ませない
  docker compose run --rm --no-deps -T "$service" python -m "$service.restore" "$@" < /dev/null
}

label() {
  case $1 in books) echo "決算（books）" ;; filing) echo "申告（filing）" ;; esac
}

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  echo "使い方: ./restore.sh <バックアップの名前> [books|filing]" >&2
  for service in books filing; do
    echo "$(label $service)のバックアップ" >&2
    run "$service" list >&2
  done
  exit 2
fi
case $1 in
  *[!0-9a-z-]* | "") echo "バックアップの名前が正しくありません" >&2; exit 2 ;;
esac
case ${2:-} in
  "" | books | filing) ;;
  *) echo "サービスは、books か filing にしてください" >&2; exit 2 ;;
esac

services=
for service in ${2:-books filing}; do
  [ -d "backup/$1/$service" ] && services="$services $service"
done
[ -n "$services" ] || { echo "バックアップがありません" >&2; exit 1; }

for service in $services; do
  run "$service" check "$1"
done

echo "次のデータを、$1 の内容に置き換えます"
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
  if ! docker compose stop "$service" || ! run "$service" restore "$1"; then
    status=1
    echo "$(label "$service")は、戻せませんでした" >&2
  fi
  if ! docker compose up -d "$service"; then
    status=1
    echo "$(label "$service")を起動できませんでした。docker compose up -d で起動してください" >&2
  fi
done
exit "$status"

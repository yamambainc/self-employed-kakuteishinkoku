#!/bin/sh
# バックアップから復元する。使い方: ./restore.sh <バックアップの名前>
#
# バックアップにあるサービスだけを戻す。すべての検査に通るまで、今のデータは変えない。
set -eu
cd "$(dirname "$0")"

run() {
  service=$1
  shift
  # 確認への答えを、コンテナに読ませない
  docker compose run --rm --no-deps -T "$service" python -m "$service.restore" "$@" < /dev/null
}

confirm() {
  printf '%s [y/N] ' "$1"
  read -r answer
  [ "$answer" = y ] || { echo "中止しました。今のデータは変えていません"; exit 1; }
}

if [ $# -ne 1 ]; then
  echo "使い方: ./restore.sh <バックアップの名前>" >&2
  for service in books filing; do
    echo "$service のバックアップ" >&2
    run "$service" list >&2
  done
  exit 2
fi
case $1 in
  *[!0-9a-z-]* | "") echo "バックアップの名前が正しくありません" >&2; exit 2 ;;
esac

services=
for service in books filing; do
  [ -d "backup/$1/$service" ] && services="$services $service"
done
[ -n "$services" ] || { echo "バックアップがありません" >&2; exit 1; }

for service in $services; do
  run "$service" check "$1"
done

case $services in
  " books filing")
    status=0
    run filing check-pair "$1" || status=$?
    case $status in
      0) ;;
      3) confirm "決算と申告の組が合っていません。それでも続けますか" ;;
      *) exit "$status" ;;
    esac
    ;;
  *)
    echo "このバックアップには、$services の分だけがあります。もう片方は今のまま残るので、決算と申告の組がずれます"
    ;;
esac
confirm "今のデータを $1 の内容に置き換えます。続けますか"

docker compose up -d objectstore
# shellcheck disable=SC2086
docker compose stop $services
status=0
restored=
for service in $services; do
  run "$service" restore "$1" && restored="$restored $service" || { status=$?; break; }
done
# shellcheck disable=SC2086
docker compose up -d $services
if [ "$status" != 0 ] && [ -n "$restored" ]; then
  echo "$restored は、もう $1 の内容に戻しています。復元の前の内容は、名前に before-restore の付いたバックアップにあります" >&2
fi
exit "$status"

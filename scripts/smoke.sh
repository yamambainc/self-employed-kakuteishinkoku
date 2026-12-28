#!/bin/sh
# 起動した環境の入口が、API と画面を返し、ほかの接続元を拒否することを確かめる。
set -eu
base=http://127.0.0.1:8080

expect() {
  want=$1
  shift
  got=$(curl -s -o /dev/null -w '%{http_code}' "$@")
  if [ "$got" != "$want" ]; then
    echo "NG: $* は $got でした（期待は $want）" >&2
    exit 1
  fi
  echo "OK: $want $*"
}

expect 200 "$base/api/books/v1/health"
expect 200 "$base/books"
expect 200 "$base/filing"
expect 200 "$base/api/filing/v1/health"
expect 200 "$base/api/export/v1/health"
# データベースの全体を渡す API に、gateway から届かない
expect 405 -X POST -H 'Content-Type: application/json' -d '{}' "$base/internal/export"
expect 405 -X POST -H 'Content-Type: application/json' -d '{}' --path-as-is "$base/api/books/v1/../../../internal/export"
expect 403 -H 'Host: example.com' "$base/api/books/v1/health"
expect 403 -X POST -H 'Origin: http://example.com' "$base/api/books/v1/health"

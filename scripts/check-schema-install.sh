#!/bin/sh
# コンテナの中のスキーマの取込が、確かめていないファイルを置かないことを確かめる。
# 国税庁のファイルは使わない。
set -eu
cd "$(dirname "$0")/.."
log=$(mktemp)
trap 'rm -f "$log"' EXIT

# 使い方: refuse <期待する文> [docker compose run の引数]
refuse() {
  expected=$1
  shift
  if docker compose run --rm --no-deps -T "$@" filing \
    python -m filing.schemas install --stdin > "$log" 2>&1; then
    echo "NG: 断りませんでした" >&2
    exit 1
  fi
  grep -q "$expected" "$log" || { cat "$log" >&2; echo "NG: 「$expected」と出ません" >&2; exit 1; }
  echo "OK: $expected"
}

echo broken | refuse "CAB ファイルを開けませんでした"
python3 scripts/make-fake-cab.py | refuse "shotoku/RKO0010-260.xsd"
# 別の番号の利用者でも、ボリュームに書いて SHA-256 の照合まで進む
python3 scripts/make-fake-cab.py | refuse "shotoku/RKO0010-260.xsd" --user 12345:12345

left=$(docker compose run --rm --no-deps -T filing ls -A /etax-schema)
[ -z "$left" ] || { echo "NG: ファイルが残っています: $left" >&2; exit 1; }
echo "OK: 何も置いていない"

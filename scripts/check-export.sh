#!/bin/sh
# 画面と同じ手順で ZIP を受け取り、壊れた証憑と、止まったサービスを、入口を通して示すことを確かめる。
# 画面のテスト（books.spec.ts）の後に実行する。証憑を壊すので、CI だけで使う。
set -eu
cd "$(dirname "$0")/.."
[ "${CI:-}" = true ] || { echo "証憑を壊すので、CI だけで実行してください" >&2; exit 1; }
api=http://127.0.0.1:8080/api/export/v1/exports
work=$(mktemp -d)
# 名指しにすると、別の名前の環境で動かしたときに、本物の証憑を壊す
volume=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/objects"}}{{.Name}}{{end}}{{end}}' "$(docker compose ps -q objectstore)")
[ -n "$volume" ] || { echo "証憑の保管場所がありません" >&2; exit 1; }

expect() { [ "$2" = "$3" ] || { echo "NG: $1 は $2 でした（期待は $3）" >&2; exit 1; }; echo "OK: $1 は $2"; }
create() { curl -fsS -H 'Content-Type: application/json' -d "$1" "$api"; }
receive() { curl -fsS -o "$work/$2" "$api/$1/download"; }
state() { curl -fsS "$api/$1"; }
# 開けて、全部のファイルの内容が一覧と合うか
verify() {
  python3 -I - "$work/$1" <<'PY'
import hashlib, json, sys, zipfile
archive = zipfile.ZipFile(sys.argv[1])
manifest = json.loads(archive.read("manifest.json"))
files = {f["path"]: f["sha256"] for p in manifest["parts"] for f in p["files"]} | manifest["texts"]
assert set(archive.namelist()) == {*files, "manifest.json"}
assert all(hashlib.sha256(archive.read(n)).hexdigest() == h for n, h in files.items())
print(len(files), [p["service"] for p in manifest["parts"]], sum(len(p["excluded"]) for p in manifest["parts"]))
PY
}

made=$(create '{}')
expect "準備の結果" "$(echo "$made" | jq -r .state)" READY
id=$(echo "$made" | jq -r .id)
receive "$id" whole.zip
verify whole.zip
expect "渡した後の状態" "$(state "$id" | jq -r .state)" DONE

echo "証憑を 1 件壊す"
key=$(python3 -I -c '
import json, sys, zipfile
m = json.loads(zipfile.ZipFile(sys.argv[1]).read("manifest.json"))
print(next(f["object_key"] for p in m["parts"] for f in p["files"] if f["path"].startswith("receipt/")))
' "$work/whole.zip")
docker run --rm -v "$volume:/objects" alpine:3 sh -c "
  f=/objects/books/$key; size=\$(stat -c %s \$f); head -c \$size /dev/zero | dd of=\$f conv=notrunc 2>/dev/null"
made=$(create '{}')
id=$(echo "$made" | jq -r .id)
if receive "$id" broken.zip; then echo "NG: 途中で失敗したのに、受け取りが成功しました" >&2; exit 1; fi
echo "OK: 途中の失敗が、受け取る側に伝わる"
if [ -e "$work/broken.zip" ] && verify broken.zip 2>/dev/null; then echo "NG: 途中の ZIP を開けます" >&2; exit 1; fi
failed=$(state "$id")
expect "壊れたときの状態" "$(echo "$failed" | jq -r .state)" FAILED
expect "壊れた理由" "$(echo "$failed" | jq -r '.problems[0].reason')" DAMAGED
allowed=$(echo "$failed" | jq -c '{allowed: [.problems[] | {service, key}]}')
id=$(create "$allowed" | jq -r .id)
receive "$id" without.zip
verify without.zip

echo "申告サービスを止める"
docker compose stop filing
expect "止まっているサービス" "$(create '{}' | jq -r '.unavailable[]')" filing
id=$(create '{"services":["books"]}' | jq -r .id) || exit 1
expect "壊れたままの状態" "$(state "$id" | jq -r .state)" READY
docker compose up --wait --wait-timeout 60
expect "一時的な写し" "$(docker compose exec -T books sh -c 'ls -A /data | grep -c export || true')" 0
rm -rf "$work"

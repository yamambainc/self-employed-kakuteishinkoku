#!/bin/sh
# 画面と同じ手順で ZIP を受け取り、壊れた証憑と、止まったサービスを、入口を通して示すことを確かめる。
# 画面のテスト（books.spec.ts）の後に実行する。証憑を壊すので、CI か check-full.sh で使う。
set -eu
cd "$(dirname "$0")/.."
. scripts/disposable.sh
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

# 除いた証憑の数
excluded() {
  python3 -I -c '
import json, sys, zipfile
m = json.loads(zipfile.ZipFile(sys.argv[1]).read("manifest.json"))
print(sum(len(p["excluded"]) for p in m["parts"]))
' "$work/$1"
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
damage() {
  docker run --rm -v "$volume:/objects" alpine:3 sh -c "
    f=/objects/books/$key; size=\$(stat -c %s \$f); head -c \$size /dev/zero | dd of=\$f conv=notrunc 2>/dev/null"
}
damage
id=$(create '{}' | jq -r .id)
receive "$id" repaired.zip
expect "バックアップから直して入れたときの、除いた証憑の数" "$(excluded repaired.zip)" 0

echo "バックアップにも無ければ、失敗を示す"
rm -rf backup/2*
damage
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
expect "決算だけの状態" "$(state "$id" | jq -r .state)" READY
docker compose up --wait --wait-timeout 60
expect "一時的な写し" "$(docker compose exec -T books sh -c 'ls -A /data | grep -c export || true')" 0
if [ "${TESTS:-}" != full ]; then
  rm -rf "$work"
  exit 0
fi

echo "壊れたままでもバックアップを取れて、同じファイルで直せる"
books=http://127.0.0.1:8080/api/books/v1
python3 -I -c '
import json, sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
m = json.loads(z.read("manifest.json"))
path = next(f["path"] for p in m["parts"] for f in p["files"] if f["object_key"] == sys.argv[2])
open(sys.argv[3], "wb").write(z.read(path))
' "$work/whole.zip" "$key" "$work/good.pdf"
backup() { curl -fsS -H 'Content-Type: application/json' -d '{}' "$books/backups" | jq -r .excluded_count; }
expect "入れられなかった証憑の数" "$(backup)" 1
repaired=$(curl -fsS -F "file=@$work/good.pdf" "$books/backups/broken-documents")
expect "直した後の状態" "$(echo "$repaired" | jq -r '.items[0].is_repaired')" true
sleep 1
expect "直した後の、入れられなかった証憑の数" "$(backup)" 0
id=$(create '{}' | jq -r .id)
receive "$id" repaired.zip
verify repaired.zip

echo "元のファイルも無いと記録すると、確認なしで除いて出力する"
rm -rf backup/2*
docker run --rm -v "$volume:/objects" alpine:3 rm "/objects/books/$key"
document=$(curl -fsS "$books/documents?limit=200" | jq -r '[.items[] | select(.kind == "RECEIPT")][0].id')
curl -fsS -X POST -H 'X-Actor: ui' -o /dev/null "$books/backups/broken-documents/$document/lost"
made=$(create '{}')
expect "記録した後の準備" "$(echo "$made" | jq -r .state)" READY
receive "$(echo "$made" | jq -r .id)" lost.zip
verify lost.zip
expect "除いた証憑の数" "$(excluded lost.zip)" 1
curl -fsS -F "file=@$work/good.pdf" -o /dev/null "$books/backups/broken-documents"

rm -rf "$work"

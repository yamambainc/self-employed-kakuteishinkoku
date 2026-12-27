#!/bin/sh
# 初回の準備。.env を作る。すでにあれば何も変えない。
set -eu
cd "$(dirname "$0")"

if [ -e .env ]; then
  echo ".env はすでにあります。変更していません。"
  exit 0
fi

random() {
  od -An -N "$1" -tx1 /dev/urandom | tr -d ' \n'
}

umask 077
sed \
  -e "s/^S3_ACCESS_KEY=.*/S3_ACCESS_KEY=$(random 16)/" \
  -e "s/^S3_SECRET_KEY=.*/S3_SECRET_KEY=$(random 32)/" \
  -e "s/^# APP_UID=.*/APP_UID=$(id -u)/" \
  -e "s/^# APP_GID=.*/APP_GID=$(id -g)/" \
  .env.example > .env.tmp
mv .env.tmp .env
echo ".env を作りました。"

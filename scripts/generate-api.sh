#!/bin/sh
# OpenAPI の定義と、画面で使う型を作り直す。
set -eu
cd "$(dirname "$0")/.."
for service in books filing; do
  uv run --quiet python -m "$service.openapi" > "web/src/api/$service.openapi.json"
done
npm --prefix web run --silent generate

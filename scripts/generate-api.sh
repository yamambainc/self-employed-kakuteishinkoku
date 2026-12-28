#!/bin/sh
# OpenAPI の定義と、画面で使う型を作り直す。
set -eu
cd "$(dirname "$0")/.."
uv run --quiet python -m books.openapi > web/src/api/books.openapi.json
uv run --quiet python -m filing.openapi > web/src/api/filing.openapi.json
uv run --quiet python -m exporter.openapi > web/src/api/export.openapi.json
npm --prefix web run --silent generate

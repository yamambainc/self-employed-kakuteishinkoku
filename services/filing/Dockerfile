FROM python:3.14.11-slim-trixie AS build
COPY --from=astral/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY services/filing ./services/filing
# ロックファイルとの一致の確認に、ワークスペースの全員の定義が要る
COPY services/books/pyproject.toml ./services/books/
COPY services/export/pyproject.toml ./services/export/
RUN uv sync --locked --no-dev --no-editable --package filing

FROM python:3.14.11-slim-trixie
# e-Tax のスキーマを取り込むコマンドが、国税庁の CAB ファイルを開くのに使う
RUN apt-get update && apt-get install -y --no-install-recommends cabextract && rm -rf /var/lib/apt/lists/*
COPY --from=build /venv /venv
# 実行する利用者の番号は compose で変えられるので、どの番号でも書けるようにする
RUN mkdir -m 0777 /data /backup /etax-schema
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1
USER 1000:1000
EXPOSE 8000
CMD ["uvicorn", "filing.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log", "--timeout-graceful-shutdown", "5"]

FROM python:3.14.11-slim-trixie AS build
COPY --from=astral/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY services/books ./services/books
# ロックファイルとの一致の確認に、ワークスペースの全員の定義が要る
COPY services/filing/pyproject.toml ./services/filing/
COPY services/export/pyproject.toml ./services/export/
RUN uv sync --locked --no-dev --no-editable --package books

FROM python:3.14.11-slim-trixie
COPY --from=build /venv /venv
# 実行する利用者の番号は compose で変えられるので、どの番号でも書けるようにする
RUN mkdir -m 0777 /data /backup
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1
USER 1000:1000
EXPOSE 8000
CMD ["uvicorn", "books.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log", "--timeout-graceful-shutdown", "5"]

FROM python:3.14.11-slim-trixie AS build
COPY --from=astral/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY services/export ./services/export
# ロックファイルとの一致の確認に、ワークスペースの全員の定義が要る
COPY services/books/pyproject.toml ./services/books/
COPY services/filing/pyproject.toml ./services/filing/
RUN uv sync --locked --no-dev --no-editable --package exporter

FROM python:3.14.11-slim-trixie
COPY --from=build /venv /venv
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1
USER 1000:1000
EXPOSE 8000
CMD ["uvicorn", "exporter.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log", "--timeout-graceful-shutdown", "5"]

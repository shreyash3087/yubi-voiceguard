FROM python:3.12.8-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /uvx /bin/

RUN useradd --create-home --shell /bin/bash callaudit
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY configs/ ./configs/
COPY data/sample/ ./data/sample/

RUN uv sync --frozen --no-dev --no-editable \
    && mkdir -p /app/build/sample_run \
    && chown -R callaudit:callaudit /app

USER callaudit

CMD ["/app/.venv/bin/python", "-m", "callaudit", "smoke", "--input", "data/sample/calls.jsonl", "--gold", "data/sample/gold.jsonl", "--out", "build/sample_run"]

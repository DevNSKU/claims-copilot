FROM python:3.12-slim-trixie AS model
WORKDIR /download
COPY scripts/download_model.py ./
RUN python download_model.py

FROM python:3.12-slim-trixie AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-build --no-install-project
COPY README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-build --no-editable

FROM python:3.12-slim-trixie
RUN useradd --system --uid 999 app
WORKDIR /app
COPY --from=builder /app/.venv ./.venv
COPY --from=model /download/models ./models
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
CMD ["uvicorn", "claims_copilot.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

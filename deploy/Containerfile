FROM ghcr.io/astral-sh/uv:0.13.0-python3.14-trixie-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src src
RUN uv sync --locked --no-dev --no-editable

FROM docker.io/library/python:3.14-slim-trixie
WORKDIR /app
COPY --from=build /app/.venv .venv
# The checkout's umask must not decide what the unprivileged user can read.
COPY --chmod=755 alembic.ini ./
COPY --chmod=755 migrations migrations
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER 1000:1000
EXPOSE 8000
# Trusts every peer's X-Forwarded-For. Publish this port only to a proxy that
# replaces the header with the one client address.
CMD ["uvicorn", "prozesswerk.api.server:create_server", "--factory", \
  "--host", "0.0.0.0", "--port", "8000", "--no-access-log", \
  "--forwarded-allow-ips", "*"]

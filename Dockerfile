# Hub image: API + scheduler + Telegram bot (+ a worker without browser, for cloud-safe stores).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH" LO2TA_DB_URL=sqlite:////data/lo2ta.db
VOLUME ["/data"]
EXPOSE 8000
CMD ["sh", "-c", "lo2ta-hub migrate && lo2ta-hub seed-sites && lo2ta-hub serve"]

# The refresh job of compose.yaml: fetches new data and builds the demo page.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
COPY . .
RUN uv sync --locked --no-dev && useradd --create-home app && mkdir -p output && chown app output
ENV UV_NO_SYNC=1 PYTHONUNBUFFERED=1
USER app
CMD ["demo/schedule.sh"]

# Cortex: serwer MCP (Streamable HTTP) z tokenami integracji.
FROM python:3.13-slim-bookworm AS build
RUN pip install --no-cache-dir uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.13-slim-bookworm
RUN useradd --create-home --uid 1000 cortex && mkdir /data && chown cortex:cortex /data
COPY --from=build --chown=cortex:cortex /app /app
ENV PATH="/app/.venv/bin:$PATH" CORTEX_HOME=/data CORTEX_DB=/data/cortex.db
USER cortex
VOLUME ["/data"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8765), 2)"
CMD ["cortex", "mcp", "--transport", "http", "--host", "0.0.0.0", "--port", "8765"]

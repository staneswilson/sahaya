FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
# Lets the same image run on Lambda (function URL -> HTTP on AWS_LWA_PORT);
# it does nothing when the container runs anywhere else.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.8.4 /lambda-adapter /opt/extensions/lambda-adapter

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY mcp_servers ./mcp_servers

RUN useradd --create-home --uid 1000 sahaya && mkdir -p /app/data/live && chown sahaya /app/data/live
USER sahaya

ENV PATH="/app/.venv/bin:$PATH" \
    LIVE_DATA_DIR=/app/data/live \
    MCP_PORT=8001
EXPOSE 8001
CMD ["python", "-m", "mcp_servers.server"]

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.8.4 /lambda-adapter /opt/extensions/lambda-adapter

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY api/aws_secrets.py ./api/aws_secrets.py
COPY bot ./bot

RUN useradd --create-home --uid 1000 sahaya
USER sahaya

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8004
# Locally run polling (`python -m bot.sahaya_bot`); on AWS Lambda run webhook (`uvicorn bot.webhook:app`).
CMD ["python", "-m", "bot.sahaya_bot"]

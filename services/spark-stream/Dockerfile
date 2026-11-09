FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY main.py ./
COPY streaming ./streaming
# non-root: the checkpoint volume and the connector cache (fetched at build time, no download at runtime) belong to this user
RUN useradd -m -u 1000 app && mkdir /checkpoints && chown app /app /checkpoints
USER app
RUN uv run --no-sync python -c "from streaming.spark import spark_session; spark_session().stop()"
CMD ["uv", "run", "--no-sync", "python", "main.py"]

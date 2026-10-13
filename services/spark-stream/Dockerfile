FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY *.py ./
# fetch the Kafka connector at build time (no download at runtime)
RUN uv run python -c "from job import spark_session; spark_session().stop()"
CMD ["uv", "run", "--no-sync", "python", "job.py"]

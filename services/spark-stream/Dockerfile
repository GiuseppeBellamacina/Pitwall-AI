FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY *.py ./
# scarica il connettore Kafka in build (niente download a runtime)
RUN uv run python -c "from job import spark_session; spark_session().stop()"
CMD ["uv", "run", "--no-sync", "python", "job.py"]

FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY main.py ./
COPY replayer ./replayer
CMD ["uv", "run", "--no-sync", "python", "-u", "main.py"]

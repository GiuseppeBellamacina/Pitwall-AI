FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY main.py ./
COPY commentator ./commentator
RUN useradd -m -u 1000 app
USER app
CMD ["uv", "run", "--no-sync", "python", "-u", "main.py"]

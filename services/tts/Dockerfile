FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
# TTS engine: piper (CPU, default) or chatterbox (GPU, see docker-compose.gpu.yml)
ARG ENGINE=piper
ENV TTS_ENGINE=${ENGINE}
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra ${ENGINE}
# Piper voices (Italian + English) baked in at build time; Chatterbox weights come from HF on first start (cache volume)
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/it/it_IT/paola/medium/it_IT-paola-medium.onnx /voices/
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/it/it_IT/paola/medium/it_IT-paola-medium.onnx.json /voices/
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx /voices/
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json /voices/
COPY *.py ./
RUN uv run --no-sync python main.py --selftest
CMD ["uv", "run", "--no-sync", "python", "-u", "main.py"]

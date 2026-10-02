FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
# motore TTS: piper (CPU, default) oppure chatterbox (GPU, vedi docker-compose.gpu.yml)
ARG ENGINE=piper
ENV TTS_ENGINE=${ENGINE}
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra ${ENGINE}
# voci Piper (italiana + inglese): scaricate in build, a runtime niente rete. Con chatterbox i pesi arrivano da HF al primo avvio (volume cache).
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/it/it_IT/paola/medium/it_IT-paola-medium.onnx /voices/
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/it/it_IT/paola/medium/it_IT-paola-medium.onnx.json /voices/
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx /voices/
ADD https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json /voices/
COPY *.py ./
RUN uv run --no-sync python main.py --selftest
CMD ["uv", "run", "--no-sync", "python", "-u", "main.py"]

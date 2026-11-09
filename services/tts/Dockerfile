# Piper voices pinned to a Hugging Face revision and checksummed; own stage so code edits never re-download them
FROM scratch AS voices
ADD --checksum=sha256:6fc918b5a0ea6137382833dddfa567bffbe6a5060c02043c87192ee59c04210c https://huggingface.co/rhasspy/piper-voices/resolve/c10ece1aade47bb51c153c893d14e5bf8e5b7117/it/it_IT/paola/medium/it_IT-paola-medium.onnx /voices/
ADD --checksum=sha256:aea19c0a7fce29fbc359b93f10e7902854401e4c95ae2ea328ae516b15d296cf https://huggingface.co/rhasspy/piper-voices/resolve/c10ece1aade47bb51c153c893d14e5bf8e5b7117/it/it_IT/paola/medium/it_IT-paola-medium.onnx.json /voices/
ADD --checksum=sha256:5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f https://huggingface.co/rhasspy/piper-voices/resolve/c10ece1aade47bb51c153c893d14e5bf8e5b7117/en/en_US/lessac/medium/en_US-lessac-medium.onnx /voices/
ADD --checksum=sha256:efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0 https://huggingface.co/rhasspy/piper-voices/resolve/c10ece1aade47bb51c153c893d14e5bf8e5b7117/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json /voices/

FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
# engine: piper (CPU, default) or chatterbox (GPU, see docker-compose.gpu.yml); Chatterbox weights come from HF on first start (cache volume)
ARG ENGINE=piper
ENV TTS_ENGINE=${ENGINE}
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra ${ENGINE}
COPY --from=voices /voices /voices
COPY main.py ./
COPY tts ./tts
CMD ["uv", "run", "--no-sync", "python", "-u", "main.py"]

# Build context: services/ (stage 1 builds the React UI, stage 2 is the gateway serving it)
FROM oven/bun:1.4.3-slim AS web
WORKDIR /web
COPY web/package.json web/bun.lock ./
RUN bun install --frozen-lockfile
COPY web/ .
RUN bun run build

FROM oven/bun:1.4.3-slim
WORKDIR /app
COPY gateway/package.json gateway/bun.lock ./
RUN bun install --frozen-lockfile --production
COPY gateway/index.ts gateway/state.ts gateway/http.ts gateway/ghost.ts ./
COPY --from=web /web/dist ./public
ENV KAFKAJS_NO_PARTITIONER_WARNING=1
USER bun
CMD ["bun", "index.ts"]

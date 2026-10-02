# build context: services/  (stage 1 compila la UI React, stage 2 è il gateway che la serve)
FROM oven/bun:1 AS web
WORKDIR /web
COPY web/package.json web/bun.lock ./
RUN bun install --frozen-lockfile
COPY web/ .
RUN bun run build

FROM oven/bun:1
WORKDIR /app
COPY gateway/package.json gateway/bun.lock ./
RUN bun install --frozen-lockfile --production
COPY gateway/index.ts gateway/ghost.ts ./
COPY --from=web /web/dist ./public
HEALTHCHECK CMD bun -e "fetch('http://localhost:3000/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
ENV KAFKAJS_NO_PARTITIONER_WARNING=1
CMD ["bun", "index.ts"]

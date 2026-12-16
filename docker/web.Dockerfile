# syntax=docker/dockerfile:1.7

FROM --platform=$BUILDPLATFORM node:24-slim AS web-builder

ENV PNPM_HOME="/pnpm"
ENV PATH="$PNPM_HOME:$PATH"

WORKDIR /src

RUN corepack enable

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.base.json ./
COPY packages/shared/package.json packages/shared/package.json
COPY packages/ui/package.json packages/ui/package.json
COPY apps/extension/package.json apps/extension/package.json
COPY apps/gateway/package.json apps/gateway/package.json
COPY apps/remote/package.json apps/remote/package.json

RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile --filter @sniffcast/remote... --ignore-scripts

COPY packages/shared packages/shared
COPY packages/ui packages/ui
COPY apps/remote apps/remote

RUN pnpm run build:remote


FROM nginx:1.27-alpine AS runtime

ENV UPSTREAM_GATEWAY=host.docker.internal:8000 \
    NGINX_ENVSUBST_FILTER=UPSTREAM_GATEWAY

COPY docker/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=web-builder /src/apps/gateway/backend/static /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1/manifest.json >/dev/null || exit 1

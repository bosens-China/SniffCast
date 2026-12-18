# syntax=docker/dockerfile:1.7

ARG CADDY_VERSION=2.9

# 轻量官方镜像阶段（certfile / acme.sh 模式使用 --target runtime-none，免拉取 Go/builder 镜像与 xcaddy 编译）
FROM caddy:${CADDY_VERSION}-alpine AS runtime-none

COPY docker/Caddyfile.https /etc/caddy/Caddyfile

EXPOSE 80 443 443/udp


# 插件构建阶段（仅需 Caddy 原生 DNS-01 插件时触发）：
# - Cloudflare:    github.com/caddy-dns/cloudflare
# - 阿里云 DNS:    github.com/caddy-dns/alidns
# - 腾讯云 DNS:    github.com/caddy-dns/tencentcloud
# - DNSPod (旧版): github.com/caddy-dns/dnspod
FROM caddy:${CADDY_VERSION}-builder AS builder

ARG SNIFFCAST_CADDY_DNS_MODULE=github.com/caddy-dns/cloudflare
COPY --from=runtime-none /usr/bin/caddy /tmp/stock-caddy
RUN if [ -n "${SNIFFCAST_CADDY_DNS_MODULE}" ] && [ "${SNIFFCAST_CADDY_DNS_MODULE}" != "none" ]; then \
        xcaddy build --output /usr/bin/caddy --with "${SNIFFCAST_CADDY_DNS_MODULE}"; \
    else \
        cp /tmp/stock-caddy /usr/bin/caddy; \
    fi


FROM runtime-none AS runtime

COPY --from=builder /usr/bin/caddy /usr/bin/caddy

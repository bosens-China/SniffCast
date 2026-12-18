#!/bin/sh
set -eu

PROVIDER="${SNIFFCAST_DNS_PROVIDER:-cloudflare}"
DNS_PLUGIN="${SNIFFCAST_ACME_DNS_PLUGIN:-}"
DOMAIN="${SNIFFCAST_HTTPS_DOMAIN:-}"
EMAIL="${SNIFFCAST_ACME_EMAIL:-}"
CERT_FILE="${SNIFFCAST_TLS_CERT_FILE:-/certs/fullchain.pem}"
KEY_FILE="${SNIFFCAST_TLS_KEY_FILE:-/certs/privkey.pem}"
RELOAD_SCRIPT="/acme.sh/reload-caddy.sh"

idle_forever() {
  trap 'exit 0' TERM INT
  while :; do
    sleep 3600 &
    wait $!
  done
}

if [ "$PROVIDER" != "certfile" ] || [ -z "$DNS_PLUGIN" ] || [ "$DNS_PLUGIN" = "none" ]; then
  echo "[acme-https] Inactive (SNIFFCAST_DNS_PROVIDER=${PROVIDER}, SNIFFCAST_ACME_DNS_PLUGIN=${DNS_PLUGIN:-<empty>}). Idling while Caddy manages TLS directly."
  idle_forever
fi

if [ -z "$DOMAIN" ]; then
  echo "[acme-https] Error: SNIFFCAST_HTTPS_DOMAIN is empty; set it in .env before enabling acme.sh." >&2
  exit 1
fi

mkdir -p "$(dirname "$CERT_FILE")" "$(dirname "$KEY_FILE")" /acme.sh

cat <<'EOF' > "$RELOAD_SCRIPT"
#!/bin/sh
set -eu
if curl -fsS --noproxy '*' --max-time 10 -X POST \
  -H "Origin: http://caddy-https:2019" \
  -H "Cache-Control: must-revalidate" \
  -H "Content-Type: text/caddyfile" \
  --data-binary @/etc/caddy/Caddyfile \
  "http://caddy-https:2019/load" >/dev/null; then
  echo "[acme-https] Reloaded Caddy TLS configuration via internal Admin API."
else
  if [ "${SNIFFCAST_ACME_BOOTSTRAP:-0}" = "1" ]; then
    echo "[acme-https] Caddy Admin API not ready during bootstrap; Caddy will load the new cert on startup."
    exit 0
  fi
  echo "[acme-https] Failed to reload Caddy via internal Admin API." >&2
  exit 1
fi
EOF
chmod +x "$RELOAD_SCRIPT"

acme.sh --set-default-ca --server letsencrypt
if [ -n "$EMAIL" ]; then
  acme.sh --register-account -m "$EMAIL" --server letsencrypt
fi

has_acme_state=0
if [ -d "/acme.sh/${DOMAIN}_ecc" ] || [ -d "/acme.sh/${DOMAIN}" ]; then
  has_acme_state=1
fi

if [ ! -s "$CERT_FILE" ] || [ ! -s "$KEY_FILE" ] || [ "$has_acme_state" -eq 0 ]; then
  echo "[acme-https] Issuing/ensuring Let's Encrypt cert for ${DOMAIN} via ${DNS_PLUGIN}..."
  issue_rc=0
  acme.sh --issue --server letsencrypt --dns "$DNS_PLUGIN" -d "$DOMAIN" || issue_rc=$?
  if [ "$issue_rc" -ne 0 ] && [ "$issue_rc" -ne 2 ]; then
    echo "[acme-https] Certificate issuance failed with exit code ${issue_rc}." >&2
    exit "$issue_rc"
  fi
fi

echo "[acme-https] Installing certificate to ${CERT_FILE} and wiring Caddy reload hook..."
SNIFFCAST_ACME_BOOTSTRAP=1 acme.sh --install-cert -d "$DOMAIN" \
  --key-file "$KEY_FILE" \
  --fullchain-file "$CERT_FILE" \
  --reloadcmd "/bin/sh ${RELOAD_SCRIPT}"

echo "[acme-https] Ready. Starting acme.sh cron daemon for automatic renewal."
exec /entry.sh daemon

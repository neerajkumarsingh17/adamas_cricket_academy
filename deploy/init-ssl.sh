#!/usr/bin/env bash
# One-time: obtain the Let's Encrypt certificate for the production stack.
# Renewal afterwards is automatic (the "certbot" service in the compose file).
#
# Prerequisites: DNS for $DOMAIN points at this server, and inbound TCP 80 and
# 443 are open (EC2 security group + any firewall).
#
# Usage: ./deploy/init-ssl.sh [email]     (no email => registers without one,
#                                          i.e. no expiry notices)
set -euo pipefail

DOMAIN="cricket.adamasunitedsports.com"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE="docker compose -p deploy -f $ROOT/deploy/docker-compose.prod.yml"
DATA="$ROOT/deploy/certbot"
EMAIL_ARG=(--register-unsafely-without-email)
[ -n "${1:-}" ] && EMAIL_ARG=(--email "$1")

if [ -f "$DATA/conf/live/$DOMAIN/fullchain.pem" ] && \
   ! openssl x509 -in "$DATA/conf/live/$DOMAIN/fullchain.pem" -noout -issuer | grep -q "CN *= *$DOMAIN"; then
  echo "Certificate for $DOMAIN already exists; nothing to do."
  exit 0
fi

echo "==> Creating temporary self-signed certificate so nginx can start"
mkdir -p "$DATA/www" "$DATA/conf/live/$DOMAIN"
openssl req -x509 -nodes -newkey rsa:2048 -days 1 -subj "/CN=$DOMAIN" \
  -keyout "$DATA/conf/live/$DOMAIN/privkey.pem" \
  -out "$DATA/conf/live/$DOMAIN/fullchain.pem" 2> /dev/null

echo "==> (Re)starting nginx"
$COMPOSE up -d --no-deps --force-recreate nginx
sleep 3

echo "==> Requesting certificate from Let's Encrypt"
# Remove the placeholder (certbot refuses to overwrite an unmanaged lineage).
$COMPOSE run --rm --no-deps --entrypoint sh certbot -c \
  "rm -rf /etc/letsencrypt/live/$DOMAIN /etc/letsencrypt/archive/$DOMAIN /etc/letsencrypt/renewal/$DOMAIN.conf"
$COMPOSE run --rm --no-deps --entrypoint certbot certbot certonly --webroot \
  -w /var/www/certbot -d "$DOMAIN" "${EMAIL_ARG[@]}" --agree-tos --non-interactive

echo "==> Reloading nginx with the real certificate"
$COMPOSE exec -T nginx nginx -s reload
$COMPOSE up -d --no-deps certbot
echo "==> Done: https://$DOMAIN"

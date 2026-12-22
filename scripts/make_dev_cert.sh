#!/bin/sh
# Self-signed HTTPS certificate for the gateway (spec 016 FR-010). Dev only: browsers will warn
# once; accept it. For a real domain use Let's Encrypt (docs/DEPLOY.md).
#   sh scripts/make_dev_cert.sh [LAN_IP]      (default 192.168.1.11)
# Writes nginx/certs/dev.crt and nginx/certs/dev.key (git-ignored). Needs Docker only.
set -e
IP="${1:-192.168.1.11}"
DIR="$(cd "$(dirname "$0")/.." && pwd)/nginx/certs"
mkdir -p "$DIR"
MSYS_NO_PATHCONV=1 docker run --rm -v "$DIR:/certs" alpine/openssl req -x509 -nodes -newkey rsa:2048 \
  -days 825 -keyout /certs/dev.key -out /certs/dev.crt -subj "/CN=build-crew-dev" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:${IP}"
echo "certificate written to $DIR (SANs: localhost, 127.0.0.1, ${IP})"

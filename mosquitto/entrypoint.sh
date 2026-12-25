#!/bin/sh
set -eu

CERT_DIR=/mosquitto/certs
mkdir -p "$CERT_DIR"

if [ ! -f "$CERT_DIR/server.crt" ] || [ ! -f "$CERT_DIR/server.key" ]; then
  echo "[ecoflow-broker] Generating self-signed TLS certificate for *.ecoflow.com..."
  openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout "$CERT_DIR/server.key" \
    -out "$CERT_DIR/server.crt" \
    -days 3650 \
    -subj "/CN=*.ecoflow.com" \
    -addext "subjectAltName=DNS:*.ecoflow.com,DNS:ecoflow.com"
  chmod 644 "$CERT_DIR/server.crt" "$CERT_DIR/server.key"
fi

exec /usr/sbin/mosquitto -c /mosquitto/config/mosquitto.conf

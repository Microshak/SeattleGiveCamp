#!/usr/bin/env bash
# Issue the console's TLS leaf from the Caddy local authority that HomeRepair,
# MicroHealth and the StackShak launcher already use.
#
# This is why https://micros.local:8100 shows a padlock on a device that has the
# Caddy root installed, without installing a second authority.  The same recipe
# lives in /media/microshak/Data3/StackShak/launcher/scripts/launcher-cert.sh;
# keep the two in step if the SAN list changes.
#
# The root key is copied out of the running homerepair-tls container into a
# private temporary directory and removed on exit.  The leaf lands in
# deploy/certs/ (mode 600 for the key, gitignored).  Re-run after a LAN address
# change or to replace an expiring leaf, then restart sgc-tls:
#
#   deploy/tls-cert.sh && systemctl --user restart sgc-tls
#
# Override with LAN_IP=…, CERT_DAYS=… or CADDY_CONTAINER=… when needed.
set -euo pipefail

DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CERT_DIR="$DIR/deploy/certs"
CADDY=${CADDY_CONTAINER:-homerepair-tls}
DAYS=${CERT_DAYS:-397}

command -v openssl >/dev/null 2>&1 || { echo "openssl is not installed" >&2; exit 1; }

TMP=$(mktemp -d "${TMPDIR:-/tmp}/sgc-cert.XXXXXX")
chmod 700 "$TMP"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

if ! docker inspect "$CADDY" >/dev/null 2>&1; then
  echo "The trusted Caddy container '$CADDY' is not running." >&2
  echo "Start it with: /home/microshak/Source/HomeRepair/scripts/tls-proxy.sh start" >&2
  exit 1
fi

docker cp "$CADDY:/data/caddy/pki/authorities/local/root.crt" "$TMP/root.crt" >/dev/null
docker cp "$CADDY:/data/caddy/pki/authorities/local/root.key" "$TMP/root.key" >/dev/null
chmod 600 "$TMP/root.key"

if [ -z "${LAN_IP:-}" ]; then
  LAN_IP=$(ip route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") {print $(i+1); exit}}')
fi
if [ -z "${LAN_IP:-}" ]; then
  LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
fi
if [ -z "${LAN_IP:-}" ]; then
  echo "Could not determine the LAN IPv4 address; set it as LAN_IP." >&2
  exit 1
fi

cat > "$TMP/leaf.cnf" <<EOF
[req]
prompt = no
distinguished_name = dn
[dn]
CN = micros.local
[v3]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @alt
authorityKeyIdentifier = keyid, issuer
subjectKeyIdentifier = hash
[alt]
DNS.1 = micros.local
DNS.2 = localhost
IP.1 = $LAN_IP
IP.2 = 127.0.0.1
IP.3 = ::1
EOF

openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -keyout "$TMP/leaf.key" -out "$TMP/leaf.csr" -config "$TMP/leaf.cnf" >/dev/null 2>&1
openssl x509 -req -in "$TMP/leaf.csr" \
  -CA "$TMP/root.crt" -CAkey "$TMP/root.key" -CAcreateserial \
  -out "$TMP/leaf.crt" -days "$DAYS" -sha256 \
  -extfile "$TMP/leaf.cnf" -extensions v3 >/dev/null 2>&1

mkdir -p "$CERT_DIR"
chmod 700 "$CERT_DIR"
install -m 600 "$TMP/leaf.key" "$CERT_DIR/micros.local.key"
install -m 644 "$TMP/leaf.crt" "$CERT_DIR/micros.local.crt"
install -m 644 "$TMP/root.crt" "$CERT_DIR/caddy-root.crt"

echo "Issued $CERT_DIR/micros.local.crt"
openssl x509 -in "$CERT_DIR/micros.local.crt" -noout -subject -issuer -dates -ext subjectAltName
echo "Restart the edge: systemctl --user restart sgc-tls"

#!/usr/bin/env bash
# Local CA + server cert for the collector's TLS OTLP/HTTP receiver (:4319).
# Copilot CLI refuses http:// OTLP endpoints (export silently disabled), so it needs https.
set -euo pipefail
umask 077   # private by default; only what the container must read is relaxed below
cd "$(dirname "$0")/.."
out=certs
mkdir -p "$out"
chmod 700 "$out"   # bind mounts of individual files below are unaffected by the parent dir mode
[ -f "$out/ca.pem" ] && { echo "$out/ca.pem exists; delete $out/ to regenerate"; exit 0; }

openssl req -x509 -newkey rsa:2048 -nodes -days 825 \
  -keyout "$out/ca.key" -out "$out/ca.pem" -subj "/CN=local-otel-ca"
openssl req -newkey rsa:2048 -nodes \
  -keyout "$out/server.key" -out "$out/server.csr" -subj "/CN=localhost"
printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' > "$out/san.ext"
openssl x509 -req -in "$out/server.csr" -CA "$out/ca.pem" -CAkey "$out/ca.key" \
  -CAcreateserial -days 825 -extfile "$out/san.ext" -out "$out/server.pem"
# CA key is only needed for signing; delete it so nothing can mint further certs trusted by ca.pem
rm -f "$out/server.csr" "$out/san.ext" "$out/ca.srl" "$out/ca.key"
# Rootless podman maps the host UID to container root, so the non-root collector user
# (10001) can only read these via "other" bits. Localhost-only cert; use
# `podman unshare chown 10001 certs/server.key && chmod 600 certs/server.key` to tighten.
chmod 644 "$out/server.key" "$out/server.pem"
echo "CA: $PWD/$out/ca.pem"

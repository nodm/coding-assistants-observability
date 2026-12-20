#!/usr/bin/env bash
# Local CA + server cert for the collector's TLS OTLP/HTTP receiver (:4319).
# Copilot CLI refuses http:// OTLP endpoints (export silently disabled), so it needs https.
set -euo pipefail
cd "$(dirname "$0")/.."
out=certs
mkdir -p "$out"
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
chmod 644 "$out/server.key"   # read by non-root collector user inside container
echo "CA: $PWD/$out/ca.pem"

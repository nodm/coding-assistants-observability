# Handoff: Copilot CLI TLS + remaining work

## Done
- Copilot CLI disables OTLP export on `http://` endpoints (incl. localhost, no override) per GitHub OTel reference.
- Added TLS OTLP/HTTP receiver `:4319` (`otlp/tls`), `scripts/gen-certs.sh`, compose mounts, README section.
- Claude Code / VS Code unchanged (`:4318`).

## To do on work laptop (WSL2)
1. Clone in WSL fs (`~/`), not `/mnt/c`.
2. `./scripts/gen-certs.sh && podman-compose up -d` (certs/ is gitignored).
3. In shell profile of whichever env runs `copilot`:
   ```
   export OTEL_EXPORTER_OTLP_ENDPOINT=https://localhost:4319
   export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
   export OTEL_EXPORTER_OTLP_CERTIFICATE=<abs path>/certs/ca.pem
   ```
4. Verify: `curl --cacert certs/ca.pem -X POST -H 'content-type: application/json' -d '{}' https://localhost:4319/v1/traces`, run `copilot -p hi`, `podman logs claude-otel-local`.
5. If nothing arrives: `OTEL_LOG_LEVEL=ALL`; check managed `telemetry` policy overriding env vars.
6. If collector can't read `server.key` (rootless podman): `podman unshare chown 10001 certs/server.key`.

## Next (after data flows)
- Check real metric names (`curl localhost:8889/metrics | grep -E 'gen_ai|github_copilot'`).
- Add panels to `github-copilot.json`: AIU (`github.copilot.nano_aiu`, root `invoke_agent` span only; summing double-counts), cache/reasoning tokens, `gen_ai.client.*` metrics.
- Keep content capture off (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT` unset).
- Local only; no Azure export (decided). Azure article's dashboards are KQL, not reusable.
- Optional: WSL section in README.

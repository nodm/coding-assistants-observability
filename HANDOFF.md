# Handoff: Copilot CLI TLS + remaining work

## Done
- Copilot CLI disables OTLP export on `http://` endpoints (incl. localhost, no override) per GitHub OTel reference.
- Added TLS OTLP/HTTP receiver `:4319` (`otlp/tls`), `scripts/gen-certs.sh`, compose mounts, README section.
- Claude Code / VS Code unchanged (`:4318`).

## Verified (2026-12-21, WSL2)
- certs generated, stack up, TLS curl returns 200, `copilot -p hi` with the 3 env vars lands traces + metrics (`service.name=github-copilot`) in Tempo/Prometheus.
- Real metrics: `gen_ai_client_inference_usage_{input,output,cache_read_input,cache_write_input,reasoning_output}_tokens_total`, `gen_ai_client_*_duration*`, `gen_ai_invoke_agent_*`, `github_copilot_{tool_call,code_lines,mcp_server_connection,sandbox_*}`. Cache/reasoning tokens already covered by the existing token panel.
- AIU is a span attribute only (no metric): added panel 30 (TraceQL table of root `invoke_agent` spans with `nano_aiu`).
- Prometheus `:8889` is not published to the host; query via `localhost:9090`.

## Remaining
- Put the 3 env vars in your shell profile (not done; user-level change).
- Keep content capture off (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT` unset).
- Local only; no Azure export (decided).
- Optional: WSL section in README; rootless podman key perms (`podman unshare chown 10001 certs/server.key`) were not needed here.

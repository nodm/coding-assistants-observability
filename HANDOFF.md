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

## Monthly AI credit tracking (added)
- Collector now uses the **contrib** image; `signaltometrics` turns root `invoke_agent` spans' `nano_aiu` into Prometheus counter `github_copilot_aiu` (credits, cumulative via `deltatocumulative`). Single OTTL condition on purpose (list entries are OR'd; child `chat` spans carry the same AIU).
- Prometheus retention raised to 90d (default 15d can't cover a month).
- Dashboard top row: gauge/used/remaining/cumulative panels, calendar month to date, limit = textbox variable `aiu_limit` (3900 AIC/user/month, from the user).
- Known limits: counter starts at first run after (re)start, so `increase()` misses that run's credits (undercount, small). Runs before this change aren't counted. Early test series carry an `exported_instance` label; queries filter `exported_instance=""`.
- Copilot's own `AI Credits` line / GitHub billing page is the source of truth.

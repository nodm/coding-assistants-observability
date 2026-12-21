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

## Always-on setup (added)
- `scripts/observability-stack.service` (copied to `~/.config/systemd/user/`, enabled) runs `podman-compose up -d` at boot; `loginctl enable-linger` is on. Stock `podman-restart.service` ignores `unless-stopped`, hence the unit.
- `~/.bashrc` `copilot` wrapper checks `:4319`, starts the stack if down, warns if still down.
- NOT done (Windows side, user's call): `.wslconfig` `vmIdleTimeout=-1` (unreliable per WSL issues #13291/#40363) and a logon task `wsl.exe -d <distro> --exec sleep infinity` to keep the VM alive. Test: `wsl --shutdown`, restart, close all terminals 10 min, `curl -k https://localhost:4319`.

## Copilot CLI metric aggregation, model/tool/MCP/skill panels (added)
- `metrics/copilot` pipeline (collector): `cumulativetodelta` (`initial_value: auto`) -> drop `service.instance.id` -> `deltatocumulative`, Copilot only, so one-shot `copilot -p` runs show in `increase()`/`rate()` panels. Other tools use the plain `metrics` pipeline.
- Month-to-date panels: model table, tool calls/failures, built-in vs hashed (probably MCP/custom) tools, MCP connections, skills (`github_copilot_skill_calls` from span attr `gen_ai.skill.name`). No MCP server names exist in the telemetry.
- Skills load automatically from `~/.agents/skills` (shared with Claude Code), e.g. `git-guardrails-claude-code` loaded on "commit and push".
- Empty panels that remain by design: sandbox (never emitted), VS Code Chat (no telemetry sent), lines of code (no edits yet).
- Restarting the collector resets counters (credits, skills, Copilot aggregates).

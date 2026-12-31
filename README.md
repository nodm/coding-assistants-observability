# AI Coding Assistant Observability Stack

A self-hosted OpenTelemetry pipeline + Grafana dashboards for monitoring your own usage of **Claude Code**, **GitHub Copilot CLI**, and **GitHub Copilot Chat (VS Code)** — cost, token usage, tool calls, latency, errors, and more.

Everything runs locally via containers (Podman or Docker). No data leaves your machine.

## Architecture

```
Claude Code ──┐
Copilot CLI ──┼──OTLP──▶ otel-collector ──┬──▶ Prometheus (metrics)
Copilot Chat ─┘        (:4317 grpc,       ├──▶ Loki       (logs)
                        :4318 http)       └──▶ Tempo      (traces)
                                                   │
                                                   ▼
                                               Grafana (:3000)
                                          (dashboards, pre-provisioned)
```

- **otel-collector** — the only ingestion point (the **contrib** image, needed for the `signaltometrics` connector). Receives OTLP over gRPC (4317), HTTP (4318) and TLS HTTP (4319, Copilot CLI) and fans out to the three backends. It also derives the `github_copilot_aiu` counter from Copilot CLI traces (see *Monthly AI credit tracking*).
- **Pushgateway** (`127.0.0.1:9091`) — receives the skill-usage counts pushed by `scripts/skill-usage.py` (see Skills); Prometheus scrapes it.
- **Prometheus** (`:9090`) — scrapes the collector's `/metrics` endpoint (exposed internally on :8889) every 15s. Stores all numeric metrics (cost, tokens, durations, counts); retention is **90 days** (default 15d can't cover a monthly total).
- **Loki** (`:3100`) — receives logs/events natively over OTLP (`/otlp` endpoint). Only Claude Code and Copilot Chat emit this signal; **Copilot CLI does not** (see Known Limitations).
- **Tempo** (`:3200`) — receives traces natively over OTLP. All three tools emit traces; Claude Code's are beta and require `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` plus `OTEL_TRACES_EXPORTER=otlp`.
- **Grafana** (`:3000`) — three dashboards, auto-provisioned from the JSON files in this repo. Anonymous access enabled (Editor role) since everything is bound to `127.0.0.1` only.

All ports are bound to `127.0.0.1` — nothing is reachable from outside your machine.

## Dashboards

| Dashboard | Covers |
|---|---|
| **Claude Code Usage** | Cost, sessions, commits, PRs, token usage, lines of code, tool-edit decisions (accept/reject, by source/language), active time, MCP connection health, API errors, hook/plugin activity, live event log, recent traces |
| **Claude Code - Session Analysis** | Per-session drill-down: a leaderboard table of all sessions (project, cost/tokens/active time/LOC/commits/PRs) to pick a session from, then a `$session_id`-scoped view — working directory/repo identity, token/cost/active-time breakdowns, tool-decision mix, tool latency (p95) and call volume by tool, that session's traces, and its raw event log |
| **GitHub Copilot Usage** | **Monthly AI credits vs limit (gauge, used, remaining, cumulative chart)**, **month-to-date model usage table (calls, token types), tool calls and failures by tool, built-in vs MCP/custom tools, MCP connections**, AI credits per CLI run, Chat calls, agent invocations, tool calls, token usage, latency (avg + p50/p95), lines of code (CLI and Chat), tool outcomes, MCP connections, tool-call latency, CLI streaming latency (time to first/per-output chunk), agent invocation duration (p50/p95), model/tool calls per invocation, CLI sandbox spawn latency and operation transitions, Chat sessions/PRs/edit decisions/edit survival/user feedback, CLI traces table, Chat event log |
| **AI Assistant Overview** | Side-by-side comparison across all three tools: cost, input/output/cache/total tokens, sessions/invocations |

## Repo contents

```
compose.yaml              # the whole stack
otel-collector.yaml       # collector config (receivers/exporters/pipelines)
prometheus.yml            # scrape config
tempo.yaml                # Tempo single-binary config
scripts/
  gen-certs.sh                   # local CA + server cert for the :4319 TLS receiver
  observability-stack.service    # systemd user unit: start the stack at boot
  skill-usage.py                 # skill usage report from local Copilot session logs
  tool-names.py                  # names for hashed tools, pushed for the dashboard to join on
grafana/provisioning/
  datasources/datasources.yaml   # Prometheus, Loki, Tempo datasources
  dashboards/dashboards.yaml     # tells Grafana where to find dashboard JSON
  dashboards/*.json              # the 4 dashboards themselves
```

Telemetry **data** (Prometheus/Loki/Tempo/Grafana state) lives in named Podman/Docker volumes, **outside** this repo — nothing sensitive (no captured prompts, emails, tokens) is ever written into these files.

---

## Setting this up on a new machine

### 1. Prerequisites

- Podman (with `podman-compose`) or Docker (with `docker compose`) — the `compose.yaml` works with either; just substitute `docker compose` for `podman-compose` below if using Docker.
- Claude Code CLI, GitHub Copilot CLI, and/or VS Code with the GitHub Copilot Chat extension — whichever of the three you actually use.

### 2. Clone and start the stack

```bash
git clone <your-repo-url> coding-assistants-observability
cd coding-assistants-observability
podman-compose up -d        # or: docker compose up -d
```

> **Note:** `compose.yaml` pins an explicit `name: claude-graphana` (a leftover from this project's original folder name). This is deliberate, not a bug — Podman/Docker Compose derives container and volume names from this project name, so changing it would create brand-new, empty volumes and orphan all historical data. Leave it as-is unless you're deliberately starting fresh.

First run pulls 5 images (~1–2 GB total). Verify everything is healthy:

```bash
podman ps --format "{{.Names}}\t{{.Status}}"
```

You should see `claude-otel-local`, `claude-prometheus`, `claude-loki`, `claude-tempo`, `claude-grafana` all `Up`.

Open **http://localhost:3000** — dashboards should already be there (no login needed).

### 3. Point each tool at the collector

None of this config lives in this repo — it's global per-tool config on each machine, so you need to set it up again on every new computer.

#### Claude Code

Add to `~/.claude/settings.json`:

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_METRICS_INCLUDE_REPOSITORY": "true",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317"
  }
}
```

`CLAUDE_CODE_ENHANCED_TELEMETRY_BETA` + `OTEL_TRACES_EXPORTER` turn on traces (beta) — per-interaction spans (`claude_code.interaction` → `llm_request`/`tool`/`hook`) with latency, token counts, and model per step, visible in the "Recent Claude Code traces" panel on the Claude Code Usage dashboard.

`OTEL_METRICS_INCLUDE_REPOSITORY` tags every metric (and event) with `vcs.repository.name`/`vcs.owner.name` from the session's git remote, so a `session.id` isn't the only way to identify a session — the Session Analysis dashboard's leaderboard shows the project name next to it, and raw session IDs stay purely as a stable row key for filtering.

Takes effect on the next new session (not the one you're editing it from).

#### GitHub Copilot CLI

Copilot CLI **disables OTLP export on any `http://` endpoint, including localhost** (per GitHub's OTel reference; no console error, only a process-log warning, and no cleartext override). It needs `https://`, so the collector exposes a TLS-only OTLP/HTTP receiver on **:4319**. Claude Code and VS Code keep using plain :4318.

One-time, per machine (before `podman-compose up -d`; `certs/` is gitignored):

```bash
./scripts/gen-certs.sh     # local CA + localhost server cert in ./certs
```

Then in your shell profile (`~/.zshrc` / `~/.bashrc`; use the absolute path to this repo's `certs/ca.pem`). A **function wrapper** scoped to `copilot` is preferable to global exports, so other OTel-aware tools aren't affected; see *Always-on setup* for a version that also checks the collector. Plain exports:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=https://localhost:4319
export OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
export OTEL_EXPORTER_OTLP_CERTIFICATE=$HOME/path/to/coding-assistants-observability/certs/ca.pem
```

`NODE_EXTRA_CA_CERTS` does **not** affect the OTLP exporter; `OTEL_EXPORTER_OTLP_CERTIFICATE` (a PEM CA bundle, merged with the OS trust store) is the supported way. Setting the endpoint auto-enables OTel (`copilot help monitoring`). Explicit `http/protobuf` avoids relying on the CLI's `http/json` default.

Other env vars `copilot help monitoring` documents but this setup leaves unset:
- `OTEL_SERVICE_NAME` / `OTEL_RESOURCE_ATTRIBUTES` — service name and custom tags (defaults already match what the dashboards assume: `github-copilot`).
- `OTEL_LOG_LEVEL` — OTel SDK diagnostic logging, for troubleshooting a dead pipeline.
- `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` — deliberately left `false` (the default). Mirrors the Claude Code content-logging flags: turning it on sends full prompt/response text, tool arguments and results, and effective sandbox filesystem rules to Loki/Tempo. Off by default for the same reason as Claude Code's flags — real content into local storage is a step up even though it never leaves this machine.

#### GitHub Copilot Chat (VS Code)

Add to VS Code's settings.json:

```json
{
  "github.copilot.chat.otel.enabled": true,
  "github.copilot.chat.otel.exporterType": "otlp-http",
  "github.copilot.chat.otel.protocol": "http/protobuf",
  "github.copilot.chat.otel.otlpEndpoint": "http://localhost:4318"
}
```

`protocol` isn't optional in practice — SigNoz's own Copilot Chat setup guide calls out that it "must be explicit," with no documented safe default. Two more settings exist but are deliberately left off: `captureContent` (prompts/responses/tool arguments — same trade-off as the CLI's content flag above) and `captureIdentity` (adds Copilot account name, OS username, and machine name to every event).

**Which settings.json depends on how VS Code runs:**
- **Plain local VS Code**: your normal user `settings.json` (`Ctrl+Shift+P` → *Preferences: Open User Settings (JSON)*).
- **Remote-WSL / Remote-SSH / Dev Containers**: the **Machine**-scoped settings for that remote (e.g. `~/.vscode-server/data/Machine/settings.json` inside the WSL distro) — your *local* Windows settings.json won't apply to the remote extension host.

Requires a window reload (`Developer: Reload Window`) after changing.

### 4. Verify end-to-end

Run each tool once, then check:

```bash
# metrics reached Prometheus?
curl -s 'http://localhost:9090/api/v1/query?query=up' | grep '"value"'

# logs reached Loki?
curl -sG 'http://localhost:3100/loki/api/v1/label/service_name/values'
# expect: ["claude-code", "copilot-chat"]  (copilot CLI never appears here — see below)
```

---

## Known limitations (found the hard way — worth knowing before you debug these again)

- **Restarting the collector resets its derived counters** (AI credits, skills, and the aggregated Copilot CLI metrics). Prometheus handles the reset, but the first run after a restart is missed. Avoid restarting it mid-session.
- **Some Copilot panels are empty by design until that telemetry exists:** sandbox spawn/policy (never emitted so far), VS Code Chat panels (no Chat telemetry sent), CLI lines of code (no edits made yet).
- **Untested:** the boot unit surviving a WSL reboot, and the Windows-side keep-alive (see *Always-on setup*).
- **GitHub Copilot CLI emits no logs/events signal.** Only traces + metrics. Confirmed via `copilot help monitoring`. The "Recent Copilot CLI traces" panel on the Copilot dashboard is the closest substitute.
- **Fixed: the "Chat calls", "Avg chat latency by model", "Chat calls by source", and "Chat latency percentiles" panels were only matching `gen_ai_client_operation_duration`, which per `copilot help monitoring` is the CLI's *non-inference* operation metric.** The actual LLM call duration for Copilot CLI is `gen_ai_client_inference_duration` — a separate histogram. These panels now match `gen_ai_client_(operation|inference)_duration(_seconds)?` so they cover both Copilot Chat (which uses `operation.duration` per its own semconv) and CLI (which uses `inference.duration`). Before this fix, CLI chat latency/volume may have been silently undercounted or missing from these four panels.
- **Copilot CLI metrics are re-accumulated in the collector.** Each `copilot` process reports under its own `service.instance.id` and its counters sit flat at their final value, which made `increase()`/`rate()` return 0 or NaN for one-shot runs. The `metrics/copilot` pipeline in `otel-collector.yaml` (Copilot only; Claude Code and VS Code use the plain `metrics` pipeline) converts them to deltas (`cumulativetodelta`, `initial_value: auto`: counts one-shot runs, but doesn't re-add the totals of a long-lived session when the collector restarts), drops the instance id and re-accumulates (`deltatocumulative`). Panels now fill in for `copilot -p` runs. `increase()` values can be fractional (Prometheus extrapolation); older per-process series from before this change remain in history. The note below describes the underlying behaviour for other sources.
- **A run shorter than the export interval reports each counter once, at its final value**, so `increase()` returns 0 for it. The "Token usage by type" panel on the Copilot dashboard therefore compares each window with the last value of the previous 30 days and counts a new series in full. Its windows match the graph step, so the legend's Total column is the sum for the selected range. "Agent turns per invocation" uses the same comparison, and the "Tool calls by tool" pie uses the month panels' first-sample-safe query. After a collector restart, the comparison counts only the difference if a new total is higher than the last total from before. Other time-series panels still use `increase()` or `rate()`.
- **Short-lived processes "disappear" from Prometheus after ~5 minutes of inactivity.** Copilot CLI runs are brief; the collector's Prometheus exporter stops re-exposing a metric ~5 min after the last update (`metric_expiration`), and Prometheus then can't extrapolate `increase()`/`rate()` for it in an instant query. This is normal, not a bug — the historical data is still there if your time range covers it.
- **Prometheus relabels the OTel "job" resource attribute to `exported_job`.** Its own scrape config already claims the `job` label, so every PromQL query that wants to distinguish tools must filter/group on `exported_job`, not `job`.
- **Use `$__rate_interval`, not `$__interval`, inside `rate()`/`increase()` in Prometheus queries.** `$__interval` is just the display resolution; when it gets close to the 15s scrape interval, Prometheus often can't find 2 samples and silently returns nothing. `$__rate_interval` is purpose-built to avoid this.
- **The Loki datasource does not support `$__rate_interval` at all** — it errors with "not a valid duration string." Use `$__interval` for Loki's `count_over_time()` queries (no staleness problem there since it counts raw log lines, not polled samples).
- **The new CLI panels (tool latency, streaming, agent invocation duration, model/tool calls per invocation, sandbox spawn latency/operation transitions/policy paths) are built from metric names and units listed in `copilot help monitoring`, not verified against live data.** Specifically unconfirmed: whether `gen_ai.invoke_agent.inference_calls`/`.tool_calls` and `github.copilot.sandbox.policy.path.count` carry a `_seconds` suffix or any suffix at all (CLI docs list them as unit-less histograms, unlike the explicitly `(histogram, seconds)` metrics); and whether `github.copilot.sandbox.operation.count` carries a label worth grouping by (its panel currently just sums total transitions). Check these three panels first if the row looks empty or flat.
- **The new VS Code Copilot Chat panels (sessions, PRs created, time to first token, edit decisions, lines of code, user feedback, edit survival) use metric and label names from the VS Code docs' literal metric list, not verified against live data.** The metric names themselves (`copilot_chat.session.count`, `copilot_chat.chat_edit.outcome.count`, `copilot_chat.lines_of_code.count`, `copilot_chat.user.feedback.count`, `copilot_chat.edit.survival.four_gram`/`.no_revert`, `copilot_chat.time_to_first_token`) are documented verbatim; the **label names** on them (`outcome`, `type`, `rating`) are a guess by analogy to Claude Code's and Copilot CLI's established label conventions — check these three panels (edit decisions, lines of code, user feedback) if they render with no legend breakdown.
- **Tempo trace panels ("Recent Copilot CLI traces", "AI credits per agent run") render in the browser** (checked at 7d and 30d ranges). Calling Grafana's `/api/ds/query` directly returns "unsupported query type: traceql" even for working panels, so test them in a browser. Tempo rejects searches wider than 7 days with HTTP 400 by default; `tempo.yaml` sets `query_frontend.search.max_duration: 0s`. Tempo keeps traces only 24h (`block_retention`), so these tables show the last day; long-term numbers come from Prometheus. In TraceQL, compare the `nano_aiu` double with `> 0.0` — `> 0` matches nothing.
- **Claude Code's "sessions" and the other tools' "invocations" aren't quite the same concept** — the Overview dashboard's session/invocation comparison is directional, not a precise apples-to-apples count.
- **Token totals differ in what they include per tool** unless you specifically use the Overview dashboard's Input/Output/Cache/Total breakdown — a naive "total tokens" sum can silently include or exclude cache tokens depending on the source.
- **The "Claude Code - Session Analysis" dashboard was built without a live stack to test against** (no containers were running at the time). It assumes: the collector's Prometheus exporter sanitizes the `session.id` resource attribute to a `session_id` label (standard OTel Collector behavior, same pattern as the existing `exported_job` rename); Loki's OTLP receiver exposes `session_id` and `duration_ms` as structured metadata queryable via `| session_id="..."` and `| unwrap duration_ms` (same style as the existing `event_name` filters); and Tempo's TraceQL accepts the unscoped `.session.id` attribute selector. Verify the leaderboard table's `merge` transform renders correctly and the Loki `unwrap` latency panel returns data before relying on either. The leaderboard's "Project" column and the "Session identity" panel carry the same assumption for `vcs.repository.name` → `vcs_repository_name` (metrics) and `workspace.host_paths`/`vcs_repository_name` as Loki structured-metadata fields reachable via `| keep`.
- **Claude Code's content-logging flags (`OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_ASSISTANT_RESPONSES`, `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_TOOL_CONTENT`, `OTEL_LOG_RAW_API_BODIES`) are deliberately left unset.** They'd put real prompt/response text, shell commands, and file contents into Loki/Tempo — strictly more useful for debugging, but a step up in what's stored even though it never leaves this machine. Set them in `~/.claude/settings.json` if you want that detail; the "Recent Claude Code traces" panel will still show spans without them, just without content attributes.

## Security notes

- Grafana has **anonymous access enabled with Editor role** (`GF_AUTH_ANONYMOUS_ENABLED=true`) and the **default `admin`/`admin` credentials were never changed**. This is fine *only* because every port in `compose.yaml` is bound to `127.0.0.1` — nothing is reachable off-box. **If you ever change a port binding to `0.0.0.0` or expose this to a network, disable anonymous auth and set `GF_SECURITY_ADMIN_PASSWORD` first.**
- Telemetry data includes your email, account/org IDs, session IDs, and (depending on config) tool arguments — it's all PII-adjacent. It stays in local Podman/Docker volumes and is never part of this git repo, but don't casually `curl` these endpoints onto a shared machine.

## Data persistence

Metrics/logs/traces/dashboards survive `podman-compose down`, container removal, and full laptop reboots — they live in named volumes (`prometheus-data`, `loki-data`, `tempo-data`, `grafana-data`) on disk, independent of container lifecycle. They are **only** destroyed by `podman-compose down -v` or an explicit `podman volume rm`. Containers auto-start only if you set up the systemd unit below (the stock `podman-restart.service` ignores `unless-stopped`); otherwise run `podman-compose up -d` after a reboot.

## Model / tool / MCP statistics

**The model usage table (calls, AI credits, tokens in millions) is not telemetry:** it comes from the Copilot CLI's session database (plus SDK apps' session logs) via `scripts/credits-usage.py` (`copilot_db_model_calls`, `copilot_db_model_tokens{type}`, `copilot_log_aic`), so it covers the whole month and isn't affected by collector restarts. The CLI reports cache reads/writes inside its `input` count; the table shows that count as Total prompt and splits it into Uncached input, Cache read and Cache write. Code the agent reads is mostly counted as cache write (first send) and cache read (later calls), so Uncached input stays small. The remaining month-to-date panels (tool bars, built-in vs hashed pie, failed tools, MCP connections) ignore the dashboard time range. Their queries use `increase()` **plus the first value of any label set that didn't exist before the range** (`min_over_time unless last_over_time(... offset $__range)`), because Prometheus' `increase()` otherwise misses the first report of a new series (e.g. the first run that uses a new model or MCP tool). The collector doesn't emit counter start times (`_created`), so Prometheus' zero-ingestion can't be used instead. They only count Copilot CLI activity since the collector began aggregating its metrics (`metrics/copilot`). Copilot metrics don't name MCP servers: `github_copilot_mcp_server_connection_count_total` has only an `outcome` label, and non-built-in tool names appear as 64-hex hashes (`<hash>/<hash>`), shown as `hashed abcd1234…/ef567890…` and treated here as probably-MCP/custom tools. Custom tools (not MCP) appear as a single hash, the SHA-256 of the tool name. The four tool panels look names up: `scripts/tool-names.py` reads the tool names from the session logs (Copilot CLI's and the agent factory's), hashes them and pushes `copilot_tool_name_info{gen_ai_tool_name,tool}` to the Pushgateway, run by the same timer as the skill usage; the queries join on it. A new tool gets its name after its first use and the next timer run, old data included, with nothing to edit. If the CLI and the factory both have a tool of the same name, the CLI's (unprefixed) name is used. A hash can still have two names in the stored history (a name changes, e.g. when a factory tool is later used by the CLI), so the queries keep one name per hash (`topk by (gen_ai_tool_name) (1, ...)`); without that the join fails with "many-to-many matching not allowed". A hash that is in no local log stays a hash. Traces are not joined: there, only the agent factory's tools listed in the collector (`transform/tool_names`) have names, `factory/<name>`. Per-MCP-server usage isn't available from this telemetry.

### Skills

Skill invocations are visible: the `skill` tool's spans carry `gen_ai.skill.name`. The collector counts them into `github_copilot_skill_calls{gen_ai_skill_name=...}` (month-to-date bar panel; same first-sample-safe `increase()` query as the other month panels, but it can still undercount after a collector restart: the counter restarts at 0 and, if it hasn't dropped below its old value, Prometheus can't see the reset. Large counters (credits) recover; small ones (skills) may not) and Tempo shows the individual uses for the last 24h. Skill content/arguments aren't captured (content capture is off). Skills used before the counter existed aren't counted.

**Skills read as files aren't in telemetry.** Agents also use skills by reading `.../skills/<name>/SKILL.md` directly with `view`/`bash`; telemetry shows only a generic tool call (arguments aren't exported), so the dashboard undercounts skill use. `scripts/skill-usage.py` counts both kinds (and per agent, including sub-agents) from the local session logs in `~/.copilot/session-state/*/events.jsonl`:

```bash
scripts/skill-usage.py                      # month to date
scripts/skill-usage.py --since 2026-12-01   # or --json for machine-readable output
```

It reads local files only and prints skill names and counts, never prompts or file contents. Session logs go back further than the dashboard counter, so its totals are higher.

**In Grafana:** the "Skill usage from session logs" table and "Skill uses by agent" bars show the same counts. A systemd user timer runs `skill-usage.py --push` every 5 minutes and sends them to a Pushgateway container (`localhost:9091`), which Prometheus scrapes as `copilot_skill_uses{skill,kind,agent}` (month to date, replaced on each push; `kind` is `tool` or `file`). Install the timer once:

```bash
cp scripts/skill-usage.service scripts/skill-usage.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now skill-usage.timer
```

The panels are only as fresh as the last run (up to 5 minutes old) and show nothing if the timer isn't installed.

## Dashboard layout

The dashboard is grouped into collapsible rows: **Common (CLI + Chat)** (the AI credit budget at the top, then panels whose queries combine both sources, split by `exported_job`), **Copilot CLI** (usage, skills, traces, and a collapsed "performance and internals" row) and **VS Code Chat** (collapsed; empty unless Chat telemetry is sent). The credit budget sits in the first row because the limit is account-wide, but its data comes from the Copilot CLI and SDK apps only (see below).

## Monthly AI credit tracking

**The top row (gauge, used, remaining) comes from local session data (the Copilot CLI and SDK apps), not telemetry.** `scripts/credits-usage.py` sums `total_nano_aiu` (1 AIC = 1e9) from the `assistant_usage_events` table of `~/.copilot/session-store.db` (opened read-only), per UTC day and model, and a timer pushes it every 5 minutes (same Pushgateway and timer as the skill usage, `copilot_log_aic{day,model,source}`). Checked against GitHub's usage page: 3,571 AIC here vs 3,573 there. (`--source logs` sums the `session.usage_record` events in `~/.copilot/session-state/*/events.jsonl` instead; some sessions lose a few records there, about 2.5% lower, so it is only a fallback.) Unlike the live counters below, it is not reset by collector restarts or reboots and covers days before telemetry was enabled. Run `scripts/credits-usage.py` for a terminal summary. It covers the Copilot CLI and the SDK apps below, on this machine only (not VS Code chat or other machines), so keep an eye on GitHub's own figure. Credits by model and by agent come from the same source and add up to the same total: sub-agent calls are attributed via the agent ids in the session logs, and main-thread calls to the custom agent selected at that time (`main` if none). The live per-agent/per-model counters described next stay as a real-time view and only count from when telemetry was enabled (and can undercount after a collector restart).

**Apps built on the Copilot SDK** keep their sessions in a folder of their own (`runtime.baseDirectory`) with session logs but no database, so the CLI's total misses them although their live telemetry shows up in the token panels. `APPS` in `scripts/credits-usage.py` lists them; their usage is added from the logs with a `source` label, and their agents appear as `<app>/<agent>`. Deleting an app's session logs removes its credits from the total. **Check which account an app uses:** if its folder has no saved login, the SDK falls back to the `gh` login, which may be a different account with its own budget. To sign it in to the right one, run `COPILOT_HOME=<the app's folder> copilot login --host <your GitHub host>`, then set that moment (UTC) as the app's third field in `APPS`. Earlier usage goes to `copilot_other_account_aic{source}`, shown in "Credits by source" but not counted against the limit. The script can't detect the account itself, so update `APPS` if the login changes.

GitHub bills Copilot in AI credits (AIC). The CLI puts them on spans as `github.copilot.nano_aiu` (1 AIC = 1e9). **Every `invoke_agent` span (the root and each sub-agent started through the `task` tool) carries only the credits of its own chat calls**, and each `chat` span carries its own too. So a run's cost is the sum over all its `invoke_agent` spans (= the sum over its `chat` spans); the root span alone misses sub-agents (e.g. 10.3 of an 86.8-credit run). The collector's `signaltometrics` connector therefore counts credits on every `invoke_agent` span as `github_copilot_aiu{gen_ai_agent_name}` (plain runs without a custom agent get `main`), invocations as `github_copilot_agent_invocations`, and credits by model from chat spans as `github_copilot_model_aiu` (same total; never add the two credit metrics). Checked against the CLI's own "Session: N AIC used": summing a session's chat spans matched it exactly. The top row of the dashboard shows month-to-date credits against the limit (default 3900, the `aiu_limit` variable); per-agent, per-model and invocation bars sit below the model/tool/skill panels. Credits counted before agent names existed show as `(before agent tracking)` and exclude sub-agents.

Caveats: it's an estimate (GitHub's billing page is the source of truth); runs made while the stack is down aren't counted; the first run after a collector restart is missed (a new counter has no earlier sample for `increase()`); history before the connector was added isn't counted. In the connector config, OTTL `conditions` entries are OR'd, so keep it a single `and` condition. Queries filter `exported_instance=""` to ignore per-process series from early testing.

## Always-on setup (WSL2 + rootless Podman)

```bash
loginctl enable-linger $USER
cp scripts/observability-stack.service ~/.config/systemd/user/   # assumes repo at ~/projects/coding-assistants-observability; edit WorkingDirectory otherwise
systemctl --user daemon-reload && systemctl --user enable --now observability-stack.service
```

Needs `systemd=true` in `/etc/wsl.conf`. WSL itself may still shut down when idle: on the Windows side try `vmIdleTimeout=-1` under `[wsl2]` in `.wslconfig` (reported unreliable, see microsoft/WSL#13291, #40363) and/or a logon task running `wsl.exe -d <distro> --exec sleep infinity`. Verify with `wsl --shutdown`, restart, close all terminals for 10 minutes, then `curl -k https://localhost:4319`.

Optional wrapper that starts the stack and warns when the collector is down (runs made then are lost):

```bash
copilot() {
  local repo=$HOME/projects/coding-assistants-observability up='timeout 1 bash -c "</dev/tcp/127.0.0.1/4319"'
  if ! eval "$up" 2>/dev/null; then
    echo "[otel] collector down, starting the stack..." >&2
    (cd "$repo" && podman-compose up -d >/dev/null 2>&1)
    for _ in {1..10}; do eval "$up" 2>/dev/null && break; sleep 1; done
    eval "$up" 2>/dev/null || echo "[otel] WARNING: stack still down; this run will NOT be counted" >&2
  fi
  OTEL_EXPORTER_OTLP_ENDPOINT=https://localhost:4319 OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf \
  OTEL_EXPORTER_OTLP_CERTIFICATE=$repo/certs/ca.pem command copilot "$@"
}
```

## Maintenance

```bash
podman-compose down           # stop everything, keep data
podman-compose up -d          # start it back up, same data
podman-compose down -v        # ⚠️ stop AND wipe all historical data
podman logs -f claude-otel-local   # debug the collector
podman logs -f claude-grafana      # debug Grafana
```

Image versions are pinned in `compose.yaml` (otelcol-contrib 0.160.0, Prometheus v3.0.1, Loki 3.3.2, Tempo 2.6.1, Grafana 11.4.0) for reproducibility — bump them deliberately, not via `:latest`.

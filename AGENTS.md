# Agent instructions

Local observability stack for AI coding assistants (Copilot CLI, VS Code Chat, Claude Code): rootless Podman on WSL2, with an OTel collector, Prometheus, Loki, Tempo, Grafana and a Pushgateway. **Read `README.md` first**; it explains the architecture, setup and known limitations. This file only lists rules that are costly to rediscover.

## Collector: be careful

- **Do not restart or recreate `claude-otel-local` while a Copilot session may be running.** A restart resets the derived counters, and small counters then undercount. `podman-compose up -d` recreates the collector whenever `compose.yaml` changes, so to start only a new service use `podman-compose up -d <service>`. Ask the user first if unsure.
- **Validate before restarting, and restart only if the exit code is 0:** `podman run --rm -v "$PWD/otel-collector.yaml:/c.yaml:ro,Z" docker.io/otel/opentelemetry-collector-contrib:0.160.0 validate --config /c.yaml`. A bad config makes the collector exit and the stack silently stops collecting.
- OTTL: entries in a `conditions` list are OR'd, so combine tests with a single `and`. `IsRootSpan()` is not defined in this version (use `attributes["gen_ai.agent.invocation.root"] == true`).
- Prometheus `increase()` misses the first sample of a new series; month-to-date panels use the first-sample-safe formula already in the dashboard (see README, "Model / tool / MCP statistics").

## Credits and the dashboard

- **The AI credit total is not telemetry.** It comes from the Copilot CLI's local database (`~/.copilot/session-store.db`) via `scripts/credits-usage.py`, pushed every 5 minutes to the Pushgateway by `scripts/skill-usage.service`/`.timer`. It matches GitHub's usage page; the live counters (`github_copilot_aiu`) only count from 21 Dec and reset on collector restarts.
- Copilot SDK apps have their own session folder and possibly **another account**; `APPS` in `credits-usage.py` says from when each one counts. Don't add usage billed to another account to the total.
- Each `invoke_agent` span carries only its own chat calls' credits (the root excludes sub-agents); sum all of them, never only the root.
- The dashboard is provisioned JSON (`grafana/provisioning/dashboards/github-copilot.json`), grouped into collapsible rows: Common (CLI + Chat), Copilot CLI, VS Code Chat. Grafana reloads edited dashboard files within 30s, with no restart, so an edit in the checkout (or a branch switch) is live at once. After editing, **check it in a browser**: Grafana's API cannot test Tempo (TraceQL) panels. Keep bar-gauge panels tall enough that values aren't clipped (names `left`, `minVizHeight`).
- Don't mix sources in one view without labelling them (month totals from the CLI data vs live telemetry); mismatched numbers were the main source of confusion.

## Privacy and safety

- Content capture stays off (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT` unset). Scripts read local files only, print names and counts (never prompts or file contents), and open the session database read-only.
- Never put the user's name, email, project names or paths in requests to outside services. Local only: no cloud/Azure export.
- Don't edit the user's skills in `~/.agents/skills`, or their Windows-side `.wslconfig`/keep-alive setup.
- `certs/` (private keys) and `.env` must never be committed.

## Workflow

- Work on a branch, open a PR, **never merge it**. Commit messages end with the co-author trailer the harness specifies.
- Update `README.md` in the same change when behavior or setup changes.

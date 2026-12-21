#!/usr/bin/env python3
"""Total Copilot CLI AI credits (AIC) per day and model from the CLI's local session data.

Why: telemetry counters reset when the collector restarts (e.g. after a reboot) and only exist from the day
telemetry was enabled. The CLI stores every API call's credits locally (1 AIC = 1e9 nano), so summing them gives a
month-to-date total that does not depend on the collector.

Sources (--source):
  db   (default) ~/.copilot/session-store.db, table assistant_usage_events (opened read-only). Checked against
       GitHub's own usage page: 3,571 AIC here vs 3,573 shown there for the same month.
  logs ~/.copilot/session-state/*/events.jsonl `session.usage_record` events. A few sessions are missing some
       records there (about 2.5% lower), so use it only if the database is unavailable.
Both match the CLI's "Session: N AIC used" for a single session.

Reads local files only; prints/pushes numbers and model names, never prompts or file contents.
Days are UTC dates of the record timestamps.

Usage: scripts/credits-usage.py [--since YYYY-MM-DD] [--dir DIR] [--limit 3900] [--push URL]
--push sends gauge copilot_log_aic{day,model} (replaced on every push) to a Prometheus Pushgateway
(job "copilot_credit_logs"). Default --since is the first day of the current UTC month.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import sqlite3
import time
import urllib.request


def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def scan(directory, since):
    seen = {}
    files = glob.glob(os.path.join(directory, "*", "events.jsonl"))
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"session.usage_record"' not in line:
                    continue
                try:
                    r = json.loads(line)
                    u = r["data"]["usage"]
                    nano = u["copilotUsage"]["totalNanoAiu"]
                except (ValueError, KeyError, TypeError):
                    continue
                day = (r.get("timestamp") or "")[:10]
                if day < since or nano is None:
                    continue
                a = u.get("accounting", {})
                seen.setdefault((a.get("sourceSessionId"), a.get("usageId"), a.get("sequence")),
                                (day, u.get("model") or "unknown", float(nano)))
    agg = collections.Counter()
    for day, model, nano in seen.values():
        agg[(day, model)] += nano / 1e9
    return agg, len(files)


def agent_names(directory):
    """From the session logs: {agent_id: sub-agent name} and {session: [(timestamp, root agent name)]}."""
    subs, roots = {}, collections.defaultdict(list)
    for path in glob.glob(os.path.join(directory, "*", "events.jsonl")):
        sid = os.path.basename(os.path.dirname(path))
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"subagent.started"' not in line and '"subagent.selected"' not in line:
                    continue
                try:
                    r = json.loads(line)
                    name = r["data"].get("agentName")
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if not name:
                    continue
                if r.get("type") == "subagent.started" and r.get("agentId"):
                    subs[r["agentId"]] = name
                elif r.get("type") == "subagent.selected" and not r.get("agentId"):
                    roots[sid].append((r.get("timestamp") or "", name))
    for v in roots.values():
        v.sort()
    return subs, roots


def scan_db(path, since, directory=None):
    """Return ({(day, model): AIC}, {model: token stats}, {agent: AIC}).

    Agent: calls made by a sub-agent carry its agent_id (name from the logs' subagent.started); the rest belong to
    the main thread, named after the custom agent selected at that time (subagent.selected), else 'main'."""
    agg = collections.Counter()
    models = {}
    agents = collections.Counter()
    subs, roots = agent_names(directory) if directory else ({}, {})
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10)
    try:
        for day, model, nano in con.execute(
                "SELECT substr(created_at,1,10), COALESCE(model,'unknown'), SUM(total_nano_aiu) "
                "FROM assistant_usage_events WHERE created_at >= ? AND total_nano_aiu IS NOT NULL "
                "GROUP BY 1, 2", (since,)):
            agg[(day, model)] += nano / 1e9
        for model, calls, inp, out, cr, cw, rs in con.execute(
                "SELECT COALESCE(model,'unknown'), COUNT(*), SUM(input_tokens), SUM(output_tokens), "
                "SUM(cache_read_tokens), SUM(cache_write_tokens), SUM(reasoning_tokens) "
                "FROM assistant_usage_events WHERE created_at >= ? AND total_nano_aiu IS NOT NULL "
                "GROUP BY 1", (since,)):
            inp, out, cr, cw, rs = (int(x or 0) for x in (inp, out, cr, cw, rs))
            # input_tokens includes cache reads and writes; split them out so the types don't overlap
            models[model] = {"calls": calls, "input": max(inp - cr - cw, 0), "cache_read": cr,
                             "cache_write": cw, "output": out, "reasoning": rs}
        for sid, aid, ts, nano in con.execute(
                "SELECT session_id, agent_id, created_at, total_nano_aiu FROM assistant_usage_events "
                "WHERE created_at >= ? AND total_nano_aiu IS NOT NULL", (since,)):
            if aid:
                name = subs.get(aid, "(unknown sub-agent)")
            else:
                name = "main"
                for t, n in roots.get(sid, ()):
                    if t <= ts:
                        name = n
                    else:
                        break
            agents[name] += nano / 1e9
    finally:
        con.close()
    return agg, models, agents


def push(url, agg, n_files, models=None, agents=None):
    lines = ["# TYPE copilot_log_aic gauge"]
    for (day, model), v in sorted(agg.items()):
        lines.append('copilot_log_aic{day="%s",model="%s"} %.4f' % (day, esc(model), v))
    if models:
        lines.append("# TYPE copilot_db_model_calls gauge")
        for m, v in sorted(models.items()):
            lines.append('copilot_db_model_calls{model="%s"} %d' % (esc(m), v["calls"]))
        lines.append("# TYPE copilot_db_model_tokens gauge")
        for m, v in sorted(models.items()):
            for t in ("input", "cache_read", "cache_write", "output", "reasoning"):
                lines.append('copilot_db_model_tokens{model="%s",type="%s"} %d' % (esc(m), t, v[t]))
    if agents:
        lines.append("# TYPE copilot_db_agent_aic gauge")
        for a, v in sorted(agents.items()):
            lines.append('copilot_db_agent_aic{agent="%s"} %.4f' % (esc(a), v))
    lines += ["# TYPE copilot_log_scan_timestamp_seconds gauge", "copilot_log_scan_timestamp_seconds %d" % time.time()]
    req = urllib.request.Request(url.rstrip("/") + "/metrics/job/copilot_credit_logs",
                                 data=("\n".join(lines) + "\n").encode(), method="PUT",
                                 headers={"Content-Type": "text/plain; version=0.0.4"})
    with urllib.request.urlopen(req, timeout=10) as r:
        print(f"pushed {len(agg)} series from {n_files} source(s), total {sum(agg.values()):.2f} AIC ({r.status})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-01"))
    ap.add_argument("--dir", default=os.path.expanduser("~/.copilot/session-state"))
    ap.add_argument("--source", choices=["db", "logs"], default="db")
    ap.add_argument("--db", default=os.path.expanduser("~/.copilot/session-store.db"))
    ap.add_argument("--limit", type=float, default=3900)
    ap.add_argument("--push", metavar="URL")
    a = ap.parse_args()
    if a.source == "db" and os.path.exists(a.db):
        (agg, models, agents), n = scan_db(a.db, a.since, a.dir), 1
    else:
        (agg, n), models, agents = scan(a.dir, a.since), None, None
    if a.push:
        return push(a.push, agg, n, models, agents)
    total = sum(agg.values())
    print(f"AI credits since {a.since} ({"database" if a.source == "db" and os.path.exists(a.db) else str(n) + " session logs"}): {total:.2f} of {a.limit:g} ({100 * total / a.limit:.1f}%)\n")
    days, mdl = collections.Counter(), collections.Counter()
    for (d, m), v in agg.items():
        days[d] += v
        mdl[m] += v
    for d in sorted(days):
        print(f"  {d}  {days[d]:8.1f}")
    print()
    for m, v in mdl.most_common():
        print(f"  {m:<20} {v:8.1f} AIC")
    if agents:
        print()
        for g, v in agents.most_common():
            print(f"  agent {g:<22} {v:8.1f} AIC")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Total Copilot CLI AI credits (AIC) per day and model from the local session logs.

Why: telemetry counters reset when the collector restarts (e.g. after a reboot) and only exist from the day
telemetry was enabled. The session logs (~/.copilot/session-state/*/events.jsonl) record every API call's
credits (`session.usage_record` -> usage.copilotUsage.totalNanoAiu, 1 AIC = 1e9), so summing them gives an
exact month-to-date total that does not depend on the collector. Checked: one session's sum equalled the
"Session: N AIC used" line printed by the CLI. Records are de-duplicated by (session id, usage id, sequence).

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


def push(url, agg, n_files):
    lines = ["# TYPE copilot_log_aic gauge"]
    for (day, model), v in sorted(agg.items()):
        lines.append('copilot_log_aic{day="%s",model="%s"} %.4f' % (day, esc(model), v))
    lines += ["# TYPE copilot_log_scan_timestamp_seconds gauge", "copilot_log_scan_timestamp_seconds %d" % time.time()]
    req = urllib.request.Request(url.rstrip("/") + "/metrics/job/copilot_credit_logs",
                                 data=("\n".join(lines) + "\n").encode(), method="PUT",
                                 headers={"Content-Type": "text/plain; version=0.0.4"})
    with urllib.request.urlopen(req, timeout=10) as r:
        print(f"pushed {len(agg)} series from {n_files} logs, total {sum(agg.values()):.2f} AIC ({r.status})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-01"))
    ap.add_argument("--dir", default=os.path.expanduser("~/.copilot/session-state"))
    ap.add_argument("--limit", type=float, default=3900)
    ap.add_argument("--push", metavar="URL")
    a = ap.parse_args()
    agg, n = scan(a.dir, a.since)
    if a.push:
        return push(a.push, agg, n)
    total = sum(agg.values())
    print(f"AI credits since {a.since} ({n} session logs): {total:.2f} of {a.limit:g} ({100 * total / a.limit:.1f}%)\n")
    days, models = collections.Counter(), collections.Counter()
    for (d, m), v in agg.items():
        days[d] += v
        models[m] += v
    for d in sorted(days):
        print(f"  {d}  {days[d]:8.1f}")
    print()
    for m, v in models.most_common():
        print(f"  {m:<20} {v:8.1f}")


if __name__ == "__main__":
    main()

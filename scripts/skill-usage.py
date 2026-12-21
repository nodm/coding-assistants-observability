#!/usr/bin/env python3
"""Count Copilot CLI skill usage from the local session logs.

The live dashboard only sees calls to the `skill` tool (span attribute gen_ai.skill.name).
Agents also use skills by reading `.../skills/<name>/SKILL.md` directly with view/bash/etc., which
telemetry shows only as a generic tool call (tool arguments aren't exported). The session logs
(~/.copilot/session-state/*/events.jsonl) do have the arguments, so this script counts both kinds.

Reads local files only; prints skill names and counts (never file contents or prompts).

Usage: scripts/skill-usage.py [--since YYYY-MM-DD] [--dir DIR] [--json]
Default --since is the first day of the current month.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import re
import sys

SKILL_PATH = re.compile(r"skills/([^/\"'\s\\]+)/SKILL\.md")


def month_start():
    t = datetime.date.today()
    return t.replace(day=1).isoformat()


def parse(path, since):
    """Yield (skill, kind, agent, tool) for each skill use in one session log."""
    agents = {}  # agentId -> agent name (from subagent.started)
    events = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    for e in events:
        if e.get("type") == "subagent.started":
            agents[e.get("agentId")] = e.get("data", {}).get("agentName")
    for e in events:
        if e.get("type") != "tool.execution_start" or (e.get("timestamp") or "")[:10] < since:
            continue
        d = e.get("data", {})
        tool, args = d.get("toolName"), d.get("arguments") or {}
        agent = agents.get(e.get("agentId"), "main")
        if tool == "skill" and isinstance(args, dict) and args.get("skill"):
            yield args["skill"], "tool", agent, tool
            continue
        m = SKILL_PATH.search(json.dumps(args))
        if m:
            yield m.group(1), "file", agent, tool


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default=month_start(), help="YYYY-MM-DD (default: first of this month)")
    ap.add_argument("--dir", default=os.path.expanduser("~/.copilot/session-state"))
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()

    skills = collections.defaultdict(lambda: {"tool": 0, "file": 0, "agents": collections.Counter(), "sessions": set()})
    agents = collections.defaultdict(collections.Counter)
    files = glob.glob(os.path.join(a.dir, "*", "events.jsonl"))
    for path in files:
        sid = os.path.basename(os.path.dirname(path))[:8]
        for skill, kind, agent, _tool in parse(path, a.since):
            s = skills[skill]
            s[kind] += 1
            s["agents"][agent] += 1
            s["sessions"].add(sid)
            agents[agent][skill] += 1

    if a.json:
        out = {k: {"skill_tool": v["tool"], "file_reads": v["file"], "agents": dict(v["agents"]),
                   "sessions": len(v["sessions"])} for k, v in skills.items()}
        json.dump({"since": a.since, "sessions_scanned": len(files), "skills": out}, sys.stdout, indent=2)
        print()
        return

    print(f"Skill usage since {a.since} ({len(files)} session logs scanned)\n")
    if not skills:
        print("No skill usage found.")
        return
    rows = sorted(skills.items(), key=lambda kv: -(kv[1]["tool"] + kv[1]["file"]))
    w = max(len(k) for k, _ in rows)
    print(f"{'skill':<{w}}  {'tool':>4}  {'file':>4}  {'total':>5}  sessions  agents")
    for k, v in rows:
        ag = ", ".join(f"{n}:{c}" for n, c in v["agents"].most_common())
        print(f"{k:<{w}}  {v['tool']:>4}  {v['file']:>4}  {v['tool'] + v['file']:>5}  {len(v['sessions']):>8}  {ag}")
    print("\nBy agent:")
    for ag, c in sorted(agents.items(), key=lambda kv: -sum(kv[1].values())):
        print(f"  {ag}: " + ", ".join(f"{k}:{n}" for k, n in c.most_common()))
    print("\ntool = via the `skill` tool (also on the dashboard); file = SKILL.md read directly (log only).")


if __name__ == "__main__":
    main()

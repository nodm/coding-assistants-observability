#!/usr/bin/env python3
"""Map Copilot's hashed tool names back to names, using local session logs.

Telemetry names an MCP tool <sha256(server)>/<sha256(tool)> and a custom tool <sha256(tool)>. The session
logs hold the real names. This publishes the pairs as copilot_tool_name_info{gen_ai_tool_name, tool}, which
the dashboard's tool panels join on. Prints names only; reads local files only.
"""
import argparse
import glob
import hashlib
import json
import os
import urllib.request

# (session log root, prefix for that root's own tools); the first root to have a name wins a clash, so that
# factory runs don't rename the CLI's tools
ROOTS = (("~/.copilot", ""), ("~/.agent-factory/copilot", "factory/"))


def digest(name):
    return hashlib.sha256(name.encode()).hexdigest()


def collect():
    names = {}
    for root, prefix in ROOTS:
        for path in glob.glob(os.path.join(os.path.expanduser(root), "session-state", "*", "events.jsonl")):
            with open(path, errors="ignore") as log:
                for line in log:
                    if '"tool.execution_start"' not in line:
                        continue
                    try:
                        data = json.loads(line).get("data", {})
                    except json.JSONDecodeError:
                        continue
                    server, tool = data.get("mcpServerName"), data.get("mcpToolName")
                    if server and tool:
                        names.setdefault(f"{digest(server)}/{digest(tool)}", f"{server}/{tool}")
                    elif data.get("toolName"):
                        # built-in tools are reported unhashed, so their entries never match
                        names.setdefault(digest(data["toolName"]), prefix + data["toolName"])
    return names


def push(url, names):
    def esc(value):
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    lines = ["# TYPE copilot_tool_name_info gauge"]
    lines += [f'copilot_tool_name_info{{gen_ai_tool_name="{h}",tool="{esc(n)}"}} 1' for h, n in names.items()]
    req = urllib.request.Request(url.rstrip("/") + "/metrics/job/copilot_tool_names",
                                 data=("\n".join(lines) + "\n").encode(), method="PUT",
                                 headers={"Content-Type": "text/plain; version=0.0.4"})
    with urllib.request.urlopen(req, timeout=10) as r:
        print(f"pushed {len(names)} tool names ({r.status})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--push", metavar="URL", help="push to a Prometheus Pushgateway instead of printing")
    a = ap.parse_args()
    names = collect()
    if a.push:
        push(a.push, names)
        return
    for hashed, name in sorted(names.items(), key=lambda kv: kv[1]):
        print(f"{hashed[:8]}  {name}")


if __name__ == "__main__":
    main()

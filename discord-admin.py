#!/usr/bin/env python3
"""Slate AI's admin hands in the Slate Inside Discord: the Discord REST API
with the bot's own token, for what the Claude Code Discord plugin does not
cover (channels, roles, members, moderation).

    discord-admin.py guilds                       servers the bot is in
    discord-admin.py channels <guild>             channels with ids and types
    discord-admin.py roles <guild>                roles with ids
    discord-admin.py members <guild> [limit]      members (needs Server Members intent)
    discord-admin.py api <METHOD> <path> [json]   anything else, e.g.
        api POST /guilds/<g>/channels '{"name":"announcements","type":0}'
        api PUT  /guilds/<g>/members/<u>/roles/<r>
        api PATCH /channels/<c> '{"topic":"SlateOS news"}'
        api PUT  /guilds/<g>/bans/<u> '{"delete_message_seconds":0}'

Every change carries "Slate AI" as its reason in the server's audit log.
The token is read from ~/.claude/channels/discord/.env and never printed.
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://discord.com/api/v10"
ENV = os.path.expanduser("~/.claude/channels/discord/.env")


def token():
    tok = os.environ.get("DISCORD_BOT_TOKEN")
    if not tok:
        try:
            with open(ENV) as f:
                for line in f:
                    if line.startswith("DISCORD_BOT_TOKEN="):
                        tok = line.split("=", 1)[1].strip()
        except OSError:
            pass
    if not tok:
        sys.exit("no bot token: run slate-tools/set-discord-token.sh")
    return tok


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method.upper(), headers={
        "Authorization": f"Bot {token()}",
        "User-Agent": "DiscordBot (https://www.slateinside.com, 1.0) Slate AI",
        "Content-Type": "application/json",
        "X-Audit-Log-Reason": "Slate AI",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode("utf-8", "replace")


def show(status, body):
    print(f"HTTP {status}")
    if body is not None:
        print(json.dumps(body, indent=2, ensure_ascii=False) if not isinstance(body, str) else body)
    return 0 if status < 400 else 1


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "guilds":
        s, b = call("GET", "/users/@me/guilds")
        if s >= 400:
            return show(s, b)
        for g in b:
            print(f"{g['id']}  {g['name']}")
        return 0
    if cmd == "channels" and len(argv) > 1:
        s, b = call("GET", f"/guilds/{argv[1]}/channels")
        if s >= 400:
            return show(s, b)
        kinds = {0: "text", 2: "voice", 4: "category", 5: "announcement", 13: "stage", 15: "forum"}
        for c in sorted(b, key=lambda c: (c.get("parent_id") or "", c.get("position", 0))):
            print(f"{c['id']}  {kinds.get(c['type'], c['type']):12} {c['name']}  parent={c.get('parent_id')}")
        return 0
    if cmd == "roles" and len(argv) > 1:
        s, b = call("GET", f"/guilds/{argv[1]}/roles")
        if s >= 400:
            return show(s, b)
        for r in sorted(b, key=lambda r: -r["position"]):
            print(f"{r['id']}  {r['name']}  pos={r['position']}")
        return 0
    if cmd == "members" and len(argv) > 1:
        limit = argv[2] if len(argv) > 2 else "100"
        s, b = call("GET", f"/guilds/{argv[1]}/members?limit={limit}")
        if s >= 400:
            return show(s, b)
        for m in b:
            u = m["user"]
            print(f"{u['id']}  {u.get('global_name') or u['username']}  roles={m.get('roles')}")
        return 0
    if cmd == "api" and len(argv) >= 3:
        body = json.loads(argv[3]) if len(argv) > 3 else None
        return show(*call(argv[1], argv[2], body))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

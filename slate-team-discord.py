#!/usr/bin/env python3
"""Copies the Discord pictures of the Team page into the account database.

The admin panel (/account/admin/team) stores a Discord user ID. This service
asks Discord for that user's picture with the Slate AI bot's token and stores
it in team_members, so the account server never holds the token and the site's
visitors never talk to Discord. New IDs are fetched within ~15 s, known ones
are looked at again every 30 minutes.

Env: DISCORD_BOT_TOKEN, SLATE_ACCOUNT_DATABASE_URL.  --once: one pass.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = "https://discord.com/api/v10"
CDN = "https://cdn.discordapp.com"
UA = "DiscordBot (https://slateinside.com, 1.0)"
MAX = 512 * 1024
PNG = b"\x89PNG\r\n\x1a\n"


def psql(sql, stdin_vars=None):
    """Values travel on stdin as \\set lines, never in the process list."""
    script = "".join(f"\\set {k} '{v}'\n" for k, v in (stdin_vars or {}).items()) + sql
    # a URL in PGDATABASE is not expanded by libpq, so split it here
    from urllib.parse import parse_qs, unquote, urlsplit
    u = urlsplit(os.environ["SLATE_ACCOUNT_DATABASE_URL"])
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "PGCONNECT_TIMEOUT": "10",
           "PGDATABASE": unquote(u.path.lstrip("/"))}
    host = q.get("host") or unquote(u.hostname or "")
    port = q.get("port") or u.port
    for key, value in (("PGHOST", host), ("PGPORT", port), ("PGUSER", unquote(u.username or "")),
                       ("PGPASSWORD", unquote(u.password or ""))):
        if value:
            env[key] = str(value)
    r = subprocess.run(["psql", "-XqAt", "-F", " ", "-v", "ON_ERROR_STOP=1"], input=script,
                       env=env, text=True, capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(f"psql: {r.stderr.strip()[:300]}")
    return [line for line in r.stdout.splitlines() if line]


def get(url, auth=False):
    headers = {"User-Agent": UA}
    if auth:
        headers["Authorization"] = "Bot " + os.environ["DISCORD_BOT_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
        body = r.read(MAX + 1)
    if len(body) > MAX:
        raise ValueError("answer too large")
    return body


def picture(uid):
    """The PNG of a user; None when Discord knows no such user."""
    try:
        user = json.loads(get(f"{API}/users/{uid}", auth=True))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    avatar = user.get("avatar")
    if avatar and re.fullmatch(r"(a_)?[0-9a-f]{32}", avatar):
        png = get(f"{CDN}/avatars/{uid}/{avatar}.png?size=128")
    else:  # no picture of their own: Discord's default one
        png = get(f"{CDN}/embed/avatars/{(int(uid) >> 22) % 6}.png")
    if not png.startswith(PNG):
        raise ValueError("not a PNG")
    return png


def one_pass():
    rows = psql("SELECT id, discord_id FROM team_members WHERE picture = 'discord' AND discord_id IS NOT NULL"
                " AND (discord_checked_at IS NULL OR discord_checked_at < now() - interval '30 minutes')"
                " ORDER BY discord_checked_at NULLS FIRST LIMIT 50;\n")
    for row in rows:
        member, uid = row.split(" ")
        if not (re.fullmatch(r"[0-9a-f-]{36}", member) and re.fullmatch(r"[0-9]{17,20}", uid)):
            continue
        try:
            png = picture(uid)
        except (OSError, ValueError) as e:
            # keep the old picture, try again in about 5 minutes
            print(f"{member}: {e}", flush=True)
            psql("UPDATE team_members SET discord_checked_at = now() - interval '25 minutes'"
                 " WHERE id = :'member'::uuid AND discord_id = :'uid';\n", {"member": member, "uid": uid})
            continue
        if png is None:
            print(f"{member}: Discord knows no such user", flush=True)
        psql("UPDATE team_members SET discord_png = decode(nullif(:'png', ''), 'hex'),"
             " discord_etag = nullif(:'etag', ''), discord_checked_at = now()"
             " WHERE id = :'member'::uuid AND discord_id = :'uid';\n",
             {"member": member, "uid": uid, "png": png.hex() if png else "",
              "etag": hashlib.sha256(png).hexdigest()[:16] if png else ""})
        if png:
            print(f"{member}: picture stored ({len(png)} bytes)", flush=True)
        time.sleep(1)


def main():
    while True:
        try:
            one_pass()
        except Exception as e:  # noqa: BLE001 -- a service: say it, go on
            if "--once" in sys.argv:
                raise
            print(f"pass failed: {e}", flush=True)
        if "--once" in sys.argv:
            return
        time.sleep(15)


if __name__ == "__main__":
    main()

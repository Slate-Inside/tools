#!/usr/bin/env python3
"""Builds the Slate Inside Discord server: roles, categories, channels,
permissions, the server icon and the welcome/rules posts. Safe to re-run:
anything that already exists (same name) is kept, not duplicated."""
import base64
import importlib.util
import json
import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("da", os.path.join(here, "discord-admin.py"))
da = importlib.util.module_from_spec(spec)
spec.loader.exec_module(da)

G = "1584489247606448272"
OWNER = "1164376204103655508"
SITE = "https://www.slateinside.com"

# permission bits
VIEW, SEND, REACT = 1 << 10, 1 << 11, 1 << 6
HISTORY, EMBED, ATTACH = 1 << 16, 1 << 14, 1 << 15
THREADS_SEND, PUB_THREADS = 1 << 38, 1 << 35
CONNECT, SPEAK = 1 << 20, 1 << 21
KICK, BAN, MANAGE_MSG, MANAGE_THREADS, TIMEOUT = 2, 4, 1 << 13, 1 << 34, 1 << 40
MANAGE_NICK, MOVE, MUTE = 1 << 27, 1 << 24, 1 << 22
ADMIN = 8


def call(method, path, body=None):
    for _ in range(5):
        s, b = da.call(method, path, body)
        if s == 429:
            time.sleep(float((b or {}).get("retry_after", 2)) + 0.5)
            continue
        if s >= 400:
            sys.exit(f"{method} {path} -> HTTP {s}: {b}")
        time.sleep(0.4)
        return b
    sys.exit(f"{method} {path}: rate limited")


# ---------- roles (top to bottom) ----------
ROLES = [
    ("Founder",        0xE5E7EB, ADMIN, True),
    ("SlateOS Team",   0xB4B9C2, KICK | BAN | MANAGE_MSG | MANAGE_THREADS | TIMEOUT | MANAGE_NICK | MOVE | MUTE, True),
    ("Moderator",      0x8B919B, KICK | MANAGE_MSG | MANAGE_THREADS | TIMEOUT | MANAGE_NICK | MOVE | MUTE, True),
    ("Contributor",    0x6E8396, 0, True),
    ("Beta Tester",    0x7C8A7A, 0, True),
    ("SlateOS User",   0x5F656E, 0, False),
    ("News Ping",      0x000000, 0, False),
]

roles = {r["name"]: r for r in call("GET", f"/guilds/{G}/roles")}
for name, color, perms, hoist in ROLES:
    if name not in roles:
        roles[name] = call("POST", f"/guilds/{G}/roles", {
            "name": name, "color": color, "permissions": str(perms),
            "hoist": hoist, "mentionable": name in ("News Ping", "Beta Tester"),
        })
        print("role +", name)
# order: just under the bot's own role. Discord only lets a bot move roles
# below its own, so this works once the owner drags "Slate AI" to the top.
cur = {r["id"]: r for r in call("GET", f"/guilds/{G}/roles")}
bot_id = next(i for i, r in cur.items() if (r.get("tags") or {}).get("bot_id"))
top = len(cur) - 1
s_, b_ = da.call("PATCH", f"/guilds/{G}/roles",
                 [{"id": bot_id, "position": top}] +
                 [{"id": roles[name]["id"], "position": top - 1 - i} for i, (name, *_ ) in enumerate(ROLES)])
print("roles ordered" if s_ < 400 else "role order: drag 'Slate AI' to the top of Server Settings > Roles, then re-run")

R = {k: v["id"] for k, v in roles.items()}
EVERYONE = G
TEAM = [R["Founder"], R["SlateOS Team"], R["Moderator"]]


def ow(role_id, allow=0, deny=0):
    return {"id": role_id, "type": 0, "allow": str(allow), "deny": str(deny)}


def read_only():
    return [ow(EVERYONE, VIEW | HISTORY | REACT, SEND | PUB_THREADS)] + [ow(t, SEND) for t in TEAM]


def team_only():
    return [ow(EVERYONE, 0, VIEW)] + [ow(t, VIEW | SEND | HISTORY) for t in TEAM]


def beta_only():
    return [ow(EVERYONE, 0, VIEW), ow(R["Beta Tester"], VIEW | SEND | HISTORY | ATTACH)] + \
           [ow(t, VIEW | SEND | HISTORY) for t in TEAM]


# ---------- layout ----------
# (category, overwrites, [(name, type, topic, overwrites)])  type: 0 text, 2 voice, 5 announcement, 15 forum
LAYOUT = [
    ("📌 Start here", None, [
        ("welcome", 0, "Welcome to Slate Inside, the home of SlateOS.", read_only()),
        ("rules", 0, "Read before posting.", read_only()),
        ("announcements", 5, f"SlateOS news. Website: {SITE}", read_only()),
        ("releases", 5, f"New SlateOS versions and updates. Download: {SITE}/en/download/", read_only()),
    ]),
    ("💬 Community", None, [
        ("general", 0, "Talk about SlateOS, Linux and anything else (keep it friendly).", None),
        ("showcase", 0, "Show off your SlateOS desktop, setup and screenshots.", None),
        ("gaming", 0, "Games on SlateOS: Steam, Proton, Wine, emulators.", None),
        ("off-topic", 0, "Anything that isn't SlateOS.", None),
    ]),
    ("🛟 Support", None, [
        ("help", 15, "Ask for help: one post per problem. Say your SlateOS version and hardware.", None),
        ("installation", 0, "Help with downloading, the USB stick and the installer.", None),
        ("windows-apps", 0, "Running Windows programs and games on SlateOS.", None),
        ("hardware", 0, "Drivers, Wi-Fi, graphics, printers, laptops.", None),
    ]),
    ("🧪 Development", None, [
        ("bug-reports", 15, "Found a bug? One post per bug: what you did, what happened, what you expected.", None),
        ("feature-requests", 15, "Ideas for SlateOS. One post per idea.", None),
        ("beta-testing", 0, "For Beta Testers: try updates before everyone else.", beta_only()),
    ]),
    ("🔒 Team", team_only(), [
        ("team-chat", 0, "SlateOS team only.", None),
        ("mod-log", 0, "Moderation notes.", None),
        ("slate-ai", 0, "Ask Slate AI to do things here.", None),
    ]),
    ("🔊 Voice", None, [
        ("General", 2, None, None),
        ("Support", 2, None, None),
        ("Gaming", 2, None, None),
    ]),
]

chans = call("GET", f"/guilds/{G}/channels")
by_name = {(c["name"], c.get("parent_id")): c for c in chans}
old_cats = {c["name"]: c for c in chans if c["type"] == 4}


def find(name, parent=None, kind=None):
    for c in chans:
        if c["name"] == name and (kind is None or c["type"] == kind) and (parent is None or c.get("parent_id") == parent):
            return c
    return None


made = {}
cat_pos = 0
for cat_name, cat_ow, items in LAYOUT:
    cat = find(cat_name, kind=4)
    if not cat:
        body = {"name": cat_name, "type": 4, "position": cat_pos}
        if cat_ow:
            body["permission_overwrites"] = cat_ow
        cat = call("POST", f"/guilds/{G}/channels", body)
        chans.append(cat)
        print("category +", cat_name)
    cat_pos += 1
    for pos, (name, kind, topic, ovw) in enumerate(items):
        # reuse the existing #general / General voice by moving them in
        c = find(name, cat["id"]) or (find(name, kind=kind) if name in ("general", "General") else None)
        if c:
            patch = {"parent_id": cat["id"], "position": pos}
            if topic and kind in (0, 5, 15):
                patch["topic"] = topic
            call("PATCH", f"/channels/{c['id']}", patch)
        else:
            body = {"name": name, "type": kind, "parent_id": cat["id"], "position": pos}
            if topic:
                body["topic"] = topic
            if ovw:
                body["permission_overwrites"] = ovw
            elif cat_ow:
                body["permission_overwrites"] = cat_ow
            s, c = da.call("POST", f"/guilds/{G}/channels", body)
            if s >= 400 and kind in (5, 15):     # needs Community: fall back to text
                body["type"] = 0
                c = call("POST", f"/guilds/{G}/channels", body)
                print(f"  ({name}: made as a text channel, Community not on)")
            elif s >= 400:
                sys.exit(f"channel {name}: HTTP {s} {c}")
            time.sleep(0.4)
            chans.append(c)
            print("channel +", name)
        made[name] = c

# drop the empty default categories once their channels moved out
chans = call("GET", f"/guilds/{G}/channels")
for cname in ("Text Channels", "Voice Channels"):
    cat = old_cats.get(cname)
    if cat and not any(c.get("parent_id") == cat["id"] for c in chans):
        call("DELETE", f"/channels/{cat['id']}")
        print("category -", cname)

# ---------- server look and basics ----------
icon = os.path.expanduser("~/Desktop/SlateOS.png")
patch = {"name": "Slate Inside", "verification_level": 1,
         "default_message_notifications": 1, "explicit_content_filter": 2,
         "system_channel_id": made["general"]["id"]}
if os.path.exists(icon):
    with open(icon, "rb") as f:
        patch["icon"] = "data:image/png;base64," + base64.b64encode(f.read()).decode()
call("PATCH", f"/guilds/{G}", patch)
print("server icon, safety and notification settings set")

# owner gets Founder
call("PUT", f"/guilds/{G}/members/{OWNER}/roles/{R['Founder']}")


# ---------- posts ----------
def post_once(channel, text):
    cid = made[channel]["id"]
    hist = call("GET", f"/channels/{cid}/messages?limit=20")
    if any(m["content"].strip() == text.strip() for m in hist):
        return
    call("POST", f"/channels/{cid}/messages", {"content": text, "allowed_mentions": {"parse": []}})
    print("posted in", channel)


post_once("welcome", f"""# Welcome to Slate Inside 👋
This is the official community for **SlateOS**, a free desktop Linux system built to be clean, fast and easy, with a grey look and Windows apps and games built in.

**Get started**
🌐 Website: {SITE}
⬇️ Download SlateOS 1.0: {SITE}/en/download/
📖 Read <#{made['rules']['id']}> first

**Where to go**
🛟 Stuck? Make a post in <#{made['help']['id']}>
🐛 Found a bug? <#{made['bug-reports']['id']}>
💡 Got an idea? <#{made['feature-requests']['id']}>
🖼️ Show your desktop in <#{made['showcase']['id']}>
📢 News lands in <#{made['announcements']['id']}> and <#{made['releases']['id']}>""")

post_once("rules", """# Rules
**1. Be kind.** No harassment, hate, slurs or personal attacks. Disagree with ideas, not people.
**2. Keep it safe for work.** No NSFW, gore or shocking content anywhere.
**3. No spam or self-promo.** No ads, invite links, or unsolicited DMs.
**4. Use the right channel.** Help goes in the help forum, bugs in bug-reports.
**5. No piracy or malware.** Don't share cracked software, or ask for it.
**6. Help well.** When asking, say your SlateOS version and hardware. When helping, be patient: everyone starts somewhere.
**7. English or French**, so the team can read it.
**8. Follow Discord's rules:** https://discord.com/terms and https://discord.com/guidelines

Breaking the rules can get you a warning, a timeout, a kick or a ban, at the team's call. See a problem? Ping a Moderator.""")

post_once("announcements", f"""# SlateOS 1.0 is out 🎉
The first version of SlateOS is here: a clean, fast desktop with a grey look, an app Store, and Windows programs and games that just work.

⬇️ Download: {SITE}/en/download/
Updates arrive automatically through the Updates app.

Thanks for being here at the very start. Tell us what you think in the community channels!""")

print("done")

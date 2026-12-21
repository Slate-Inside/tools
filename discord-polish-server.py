#!/usr/bin/env python3
"""Second pass on the Slate Inside Discord: welcome screen, forum tags and
guidelines, AutoMod, a SlateOS emoji, #faq and #introductions. Re-runnable."""
import base64
import importlib.util
import io
import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("da", os.path.join(here, "discord-admin.py"))
da = importlib.util.module_from_spec(spec)
spec.loader.exec_module(da)

G = "1584489247606448272"
SITE = "https://www.slateinside.com"


def call(method, path, body=None, ok_fail=False):
    for _ in range(6):
        s, b = da.call(method, path, body)
        if s == 429:
            time.sleep(float((b or {}).get("retry_after", 2)) + 0.5)
            continue
        time.sleep(0.4)
        if s >= 400:
            if ok_fail:
                print(f"  ! {method} {path}: HTTP {s} {str(b)[:300]}")
                return None
            sys.exit(f"{method} {path} -> HTTP {s}: {b}")
        return b
    sys.exit("rate limited")


chans = call("GET", f"/guilds/{G}/channels")
C = {c["name"]: c for c in chans}
CAT = {c["name"]: c["id"] for c in chans if c["type"] == 4}
roles = {r["name"]: r["id"] for r in call("GET", f"/guilds/{G}/roles")}
VIEW, SEND, HISTORY, REACT, PUB_THREADS = 1 << 10, 1 << 11, 1 << 16, 1 << 6, 1 << 35

# ---------- new channels ----------
def ensure(name, kind, cat, pos, topic, overwrites=None):
    if name in C:
        return C[name]
    body = {"name": name, "type": kind, "parent_id": CAT[cat], "position": pos, "topic": topic}
    if overwrites:
        body["permission_overwrites"] = overwrites
    c = call("POST", f"/guilds/{G}/channels", body)
    C[name] = c
    print("channel +", name)
    return c


ro = [{"id": G, "type": 0, "allow": str(VIEW | HISTORY | REACT), "deny": str(SEND | PUB_THREADS)}] + \
     [{"id": roles[r], "type": 0, "allow": str(SEND), "deny": "0"} for r in ("Founder", "SlateOS Team", "Moderator")]
ensure("faq", 0, "📌 Start here", 2, "Quick answers to common questions.", ro)
ensure("introductions", 0, "💬 Community", 1, "New here? Say hi and tell us what you use your computer for.")

# order inside Start here / Community
for i, n in enumerate(["welcome", "rules", "faq", "announcements", "releases"]):
    call("PATCH", f"/channels/{C[n]['id']}", {"position": i})
for i, n in enumerate(["general", "introductions", "showcase", "gaming", "off-topic"]):
    call("PATCH", f"/channels/{C[n]['id']}", {"position": i})

# slowmode where spam hurts most
call("PATCH", f"/channels/{C['introductions']['id']}", {"rate_limit_per_user": 60})
call("PATCH", f"/channels/{C['showcase']['id']}", {"rate_limit_per_user": 30})

# ---------- forums: tags, guidelines, reactions ----------
def tag(name, emoji, moderated=False):
    return {"name": name, "emoji_name": emoji, "moderated": moderated}


FORUMS = {
    "help": ("**Before posting:** search the forum first. Then make one post per problem with:\n"
             "• your SlateOS version (Settings → About)\n• your computer / graphics card\n"
             "• what you did, what happened, any error text or a screenshot\n"
             "When it's fixed, add the **Solved** tag.",
             [tag("Installation", "💿"), tag("Wi-Fi & network", "📶"), tag("Graphics & display", "🖥️"),
              tag("Sound", "🔊"), tag("Windows apps", "🪟"), tag("Gaming", "🎮"), tag("Updates", "⬆️"),
              tag("Hardware", "🔧"), tag("Other", "❓"), tag("Solved", "✅")], "👀"),
    "bug-reports": ("**One bug per post.** Please include:\n1. SlateOS version and computer\n"
                    "2. Steps to make it happen\n3. What you expected\n4. What happened instead (screenshots help)\n"
                    "The team tags posts as they're looked at.",
                    [tag("Installer", "💿"), tag("Desktop", "🖥️"), tag("Apps", "📦"), tag("Store", "🛍️"),
                     tag("Settings", "⚙️"), tag("Windows apps", "🪟"), tag("Updates", "⬆️"),
                     tag("Confirmed", "🔍", True), tag("Fixed", "✅", True), tag("Can't reproduce", "🤷", True),
                     tag("Duplicate", "📑", True)], "🐛"),
    "feature-requests": ("**One idea per post.** Say what you'd like and why it would help you. "
                         "Vote with 👍 on ideas you want.",
                         [tag("Desktop", "🖥️"), tag("Apps", "📦"), tag("Gaming", "🎮"), tag("Windows apps", "🪟"),
                          tag("Look & feel", "🎨"), tag("Website", "🌐"),
                          tag("Planned", "🗺️", True), tag("In progress", "🚧", True), tag("Done", "✅", True),
                          tag("Not planned", "❌", True)], "👍"),
}
for name, (guide, tags, reaction) in FORUMS.items():
    c = C[name]
    have = {t["name"]: t for t in c.get("available_tags", [])}
    merged = [dict(have.get(t["name"], {}), **t) for t in tags]
    call("PATCH", f"/channels/{c['id']}", {
        "topic": guide, "available_tags": merged,
        "default_reaction_emoji": {"emoji_name": reaction},
        "default_sort_order": 0, "default_forum_layout": 1,
    })
    print("forum tags/guidelines:", name)

# ---------- emoji: the SlateOS logo ----------
emojis = call("GET", f"/guilds/{G}/emojis")
if not any(e["name"] == "slateos" for e in emojis):
    src = os.path.expanduser("~/Desktop/SlateOS.png")
    try:
        from PIL import Image
        im = Image.open(src).convert("RGBA")
        im.thumbnail((128, 128))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        data = buf.getvalue()
    except Exception:
        data = open(src, "rb").read()
    if call("POST", f"/guilds/{G}/emojis",
            {"name": "slateos", "image": "data:image/png;base64," + base64.b64encode(data).decode()}, ok_fail=True):
        print("emoji + :slateos:")
emoji = next((e for e in call("GET", f"/guilds/{G}/emojis") if e["name"] == "slateos"), None)
EMO = f"<:slateos:{emoji['id']}>" if emoji else "🪨"

# ---------- welcome screen ----------
call("PATCH", f"/guilds/{G}/welcome-screen", {
    "enabled": True,
    "description": "The home of SlateOS: a clean, fast, free desktop. Grab it, get help, and share your setup.",
    "welcome_channels": [
        {"channel_id": C["rules"]["id"], "description": "Read the rules", "emoji_name": "📜"},
        {"channel_id": C["announcements"]["id"], "description": "SlateOS news", "emoji_name": "📢"},
        {"channel_id": C["help"]["id"], "description": "Get help with SlateOS", "emoji_name": "🛟"},
        {"channel_id": C["introductions"]["id"], "description": "Say hi", "emoji_name": "👋"},
        {"channel_id": C["showcase"]["id"], "description": "Show off your desktop", "emoji_name": "🖼️"},
    ],
}, ok_fail=True)
print("welcome screen set")

# ---------- AutoMod ----------
existing = {r["name"] for r in call("GET", f"/guilds/{G}/auto-moderation/rules")}
modlog = C["mod-log"]["id"]
exempt = [roles[r] for r in ("Founder", "SlateOS Team", "Moderator")]
block = lambda msg: [{"type": 1, "metadata": {"custom_message": msg}},
                     {"type": 2, "metadata": {"channel_id": modlog}}]
RULES = [
    ("Block slurs and sexual content", 4, {"presets": [1, 2, 3]}, block("That message was blocked by AutoMod.")),
    ("Block spam", 3, {}, [{"type": 1, "metadata": {"custom_message": "Looks like spam."}},
                           {"type": 2, "metadata": {"channel_id": modlog}}]),
    ("Mention spam", 5, {"mention_total_limit": 6, "mention_raid_protection_enabled": True},
     block("Too many mentions.") + [{"type": 3, "metadata": {"duration_seconds": 600}}]),
    ("No invite links or scams", 1, {
        "keyword_filter": ["discord.gg/*", "*discord.com/invite/*", "*free nitro*", "*steamcommunity.ru*",
                           "*nitro gift*", "*airdrop*", "*claim your reward*"],
        "allow_list": ["discord.gg/adxWFNK3PQ"],
     }, block("Invite links and scam links aren't allowed here.")),
]
for name, trig, meta, actions in RULES:
    if name in existing:
        continue
    body = {"name": name, "event_type": 1, "trigger_type": trig, "actions": actions,
            "enabled": True, "exempt_roles": exempt}
    if meta:
        body["trigger_metadata"] = meta
    if call("POST", f"/guilds/{G}/auto-moderation/rules", body, ok_fail=True):
        print("automod +", name)


# ---------- posts ----------
def post_once(channel, text, marker):
    cid = C[channel]["id"]
    hist = call("GET", f"/channels/{cid}/messages?limit=30")
    if any(marker in m["content"] for m in hist):
        return
    m = call("POST", f"/channels/{cid}/messages", {"content": text, "allowed_mentions": {"parse": []}})
    print("posted in", channel)
    return m


post_once("faq", f"""# {EMO} SlateOS FAQ
**Is SlateOS free?**
Yes, completely free, no account needed.

**Where do I get it?**
{SITE}/en/download/ : download the file, put it on a USB stick, and start your computer from it.

**Will it run on my computer?**
Most PCs from the last 10 years: 64-bit, 4 GB RAM (8 GB is nicer), 40 GB of space.

**Can I run Windows programs and games?**
Yes. Many Windows apps and games run directly; Steam games run through Proton. Ask in <#{C['windows-apps']['id']}> or <#{C['gaming']['id']}>.

**How do updates work?**
The Updates app installs them for you. No need to download SlateOS again.

**Can I try it without installing?**
Yes: the USB stick runs SlateOS live, so you can look around before installing.

**I'm stuck. What now?**
Make a post in <#{C['help']['id']}> with your SlateOS version and computer model.

**Found a bug or have an idea?**
<#{C['bug-reports']['id']}> and <#{C['feature-requests']['id']}>.""", "SlateOS FAQ")

post_once("introductions", """# 👋 Introduce yourself!
Tell us a bit about you:
• What do you use your computer for?
• New to Linux, or been around a while?
• What made you try SlateOS?""", "Introduce yourself")

print("done")

# SPDX-License-Identifier: GPL-3.0-or-later
"""The Slate Console's pages beyond the ISO build: updates, services, the
website and mirrors, the repos, and everything sent to the phone.

Everything slow (the network, git, systemctl) is read on a worker thread
every minute; the pages only draw what it found. Nothing here changes
anything: the console watches, the tools act.
"""
import glob
import json
import os
import re
import subprocess
import threading
import time
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

SRC = os.path.expanduser("~/Desktop/SlateOS")
STATE = os.path.expanduser("~/.local/state/slate")
ACTIVITY = os.path.join(STATE, "activity.log")      # every phone push (notify-phone.sh)
SHIP_STATUS = os.path.join(STATE, "ship-status.json")   # the update being shipped (ship-update.sh)
SHIPS = os.path.join(STATE, "ships.jsonl")           # every update shipped
VAULT_LOG = os.path.expanduser("~/Desktop/slateOS-vault/Log")
APT = "/srv/publish/apt"
CHANNELS = [("Stable", "resolute"), ("Public Beta", "resolute-public-beta"),
            ("Beta", "resolute-beta"), ("Dev", "resolute-dev")]
SERVICES = [
    ("Account server", "slate-account-server.service", "system"),
    ("Cloudflare tunnel", "cloudflared-slate.service", "system"),
    ("Account backups", "slate-account-backup.timer", "system"),
    ("Mail relay (msmtp)", None, None),
]
WEB = [
    ("Website", "https://www.slateinside.com/"),
    ("Download page", "https://www.slateinside.com/en/download/"),
    ("Account server", "https://account.slateinside.com/healthz"),
    ("Team list (API)", "https://account.slateinside.com/v1/team"),
    ("Updates: dl.slateinside.com", "https://dl.slateinside.com/apt/dists/resolute/InRelease"),
    ("Updates: GitHub mirror", "https://slate-inside.github.io/packages/dists/resolute/InRelease"),
    ("ISO 1.0 on dl.slateinside.com", "https://dl.slateinside.com/iso/1.0/SHA256SUMS"),
]
GH = os.path.expanduser("~/.local/bin/gh")
OK, WARN, BAD, IDLE = "#3f9b5a", "#d39b2a", "#c94a4a", "#8a8d94"


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def http(url, timeout=12):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "slate-console"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(400000)
            return r.status, round((time.time() - t0) * 1000), body
    except urllib.error.HTTPError as e:
        return e.code, round((time.time() - t0) * 1000), b""
    except Exception:
        return 0, round((time.time() - t0) * 1000), b""


def ago(t):
    if not t:
        return "-"
    s = max(0, time.time() - t)
    if s < 90:
        return f"{int(s)} s ago"
    if s < 5400:
        return f"{int(s // 60)} min ago"
    if s < 172800:
        return f"{s / 3600:.1f} h ago"
    return f"{int(s // 86400)} days ago"


def esc(s):
    return GLib.markup_escape_text(str(s))


def dot(colour):
    return f'<span foreground="{colour}">●</span>'


# ------------------------------------------------------------- collectors
def collect_services():
    out = []
    for name, unit, _ in SERVICES:
        if unit is None:
            ok = os.path.exists("/etc/msmtprc")
            out.append((name, OK if ok else WARN, "configured" if ok else "not set up", ""))
            continue
        _, active = run(["systemctl", "is-active", unit])
        _, since = run(["systemctl", "show", unit, "-p", "ActiveEnterTimestamp", "--value"])
        extra = ""
        if unit.endswith(".timer"):
            _, last = run(["systemctl", "show", unit.replace(".timer", ".service"),
                           "-p", "ExecMainExitTimestamp", "--value"])
            _, res = run(["systemctl", "show", unit.replace(".timer", ".service"), "-p", "Result", "--value"])
            _, nxt = run(["systemctl", "show", unit, "-p", "NextElapseUSecRealtime", "--value"])
            extra = f"last run {last or '-'} ({res or '-'}), next {nxt or '-'}"
            colour = OK if active == "active" and res in ("success", "") else BAD
        else:
            colour = OK if active == "active" else BAD
        out.append((name, colour, active or "unknown", extra or (f"since {since}" if since else "")))
    for name, pat in (("Heat guard", "heat-guard.sh"), ("Phone alerts for builds", "build-notify.sh"),
                      ("ISO build", "build-iso-root.sh"), ("Update being shipped", "ship-update.sh")):
        rc, _ = run(["pgrep", "-f", pat])
        busy = rc == 0
        colour = (OK if busy else IDLE) if name in ("ISO build", "Update being shipped") else (OK if busy else IDLE)
        out.append((name, colour, "running" if busy else "not running", ""))
    return out


def collect_web():
    out = []
    bodies = {}
    for name, url in WEB:
        code, ms, body = http(url)
        bodies[url] = body
        colour = OK if code == 200 and ms < 3000 else WARN if code == 200 else BAD
        out.append((name, colour, f"{code or 'no answer'} · {ms} ms", url))
    a = bodies.get(WEB[4][1]) or b""
    b = bodies.get(WEB[5][1]) or b""
    if a and b:
        same = a == b
        out.append(("Mirrors in step", OK if same else WARN,
                    "same signed tree" if same else "GitHub copy is behind dl.slateinside.com", ""))
    rc, js = run([GH, "run", "list", "-R", "Slate-Inside/website", "-L", "1",
                  "--json", "status,conclusion,headBranch,createdAt,displayTitle"])
    if rc == 0 and js:
        try:
            r = json.loads(js)[0]
            state = r.get("conclusion") or r.get("status")
            colour = OK if state == "success" else WARN if r.get("status") != "completed" else BAD
            out.append(("Website deploy (GitHub Actions)", colour,
                        f"{state} · {r.get('headBranch')}", r.get("displayTitle", "")[:70]))
        except (ValueError, IndexError):
            pass
    return out


def collect_channels():
    rows = []
    for label, suite in CHANNELS:
        rel = os.path.join(APT, "dists", suite, "Release")
        try:
            st = os.stat(rel)
            date = ""
            with open(rel, errors="replace") as f:
                for line in f:
                    if line.startswith("Date:"):
                        date = line[5:].strip()
                        break
            pk = os.path.join(APT, "dists", suite, "main", "binary-amd64", "Packages")
            n = 0
            if os.path.exists(pk):
                with open(pk, errors="replace") as f:
                    n = sum(1 for line in f if line.startswith("Package:"))
            rows.append((label, OK, f"{n} packages", f"signed {date or ago(st.st_mtime)}"))
        except OSError:
            rows.append((label, BAD, "not published", ""))
    return rows


def collect_repos():
    rows = []
    for d in sorted(glob.glob(os.path.join(SRC, "*", ".git"))):
        repo = os.path.dirname(d)
        name = os.path.basename(repo)
        _, dirty = run(["git", "-C", repo, "status", "--porcelain"])
        _, ahead = run(["git", "-C", repo, "rev-list", "--count", "@{u}..HEAD"])
        _, last = run(["git", "-C", repo, "log", "-1", "--format=%ct\t%s"])
        n_dirty = len([x for x in dirty.splitlines() if x.strip()])
        try:
            n_ahead = int(ahead or 0)
        except ValueError:
            n_ahead = 0
        t, _, subject = last.partition("\t")
        colour = OK if not n_dirty and not n_ahead else WARN
        state = []
        if n_dirty:
            state.append(f"{n_dirty} changed file(s)")
        if n_ahead:
            state.append(f"{n_ahead} commit(s) not pushed")
        rows.append((name, colour, ", ".join(state) or "in step with GitHub",
                     f"{ago(int(t)) if t.isdigit() else '-'} · {subject[:70]}"))
    return rows


def read_activity(n=200):
    try:
        with open(ACTIVITY, errors="replace") as f:
            lines = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        parts = line.rstrip("\n").split("\t")
        if len(parts) >= 3 and parts[0].isdigit():
            out.append((int(parts[0]), parts[1], parts[2], parts[3] if len(parts) > 3 else "3"))
    return out


def read_ship():
    try:
        with open(SHIP_STATUS) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = None
    hist = []
    try:
        with open(SHIPS) as f:
            for line in f:
                try:
                    hist.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return st, list(reversed(hist[-50:]))



# ------------------------------------------------------------- release
RELEASES = "/srv/publish/release"
UPLOAD_MBPS = 5.0          # measured to R2 from this laptop, 2026-12-20
RELEASE_APPS = ["base", "installer", "settings", "store"]


def latest_release():
    best = None
    for f in glob.glob(os.path.join(RELEASES, "*", "release.json")):
        try:
            with open(f) as fh:
                r = json.load(fh)
            r["_dir"] = os.path.dirname(f)
            if best is None or os.path.getmtime(f) > best["_mtime"]:
                r["_mtime"] = os.path.getmtime(f)
                best = r
        except (OSError, ValueError):
            pass
    return best


def head(url, timeout=12):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "slate-console"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, int(r.headers.get("Content-Length") or 0)
    except urllib.error.HTTPError as e:
        return e.code, 0
    except Exception:
        return 0, 0


def collect_release():
    """The release checklist, each step checked for real, with the time left."""
    rel = latest_release()
    if not rel:
        return None
    ver, iso, size = rel["release"], rel["iso"], rel.get("size", 0)
    st, hist = read_ship()
    marker = f"SlateOS {ver}"
    shipped = {h.get("app") for h in hist if h.get("state") == "done" and marker in (h.get("message") or "")}
    durations = [h["ended"] - h["started"] for h in hist
                 if h.get("state") == "done" and h.get("ended") and h.get("started")
                 and 60 < h["ended"] - h["started"] < 7200]
    per_app = (sum(durations) / len(durations)) if durations else 900
    shipping = st and st.get("state") == "running"
    rc_ship, _ = run(["pgrep", "-f", "ship-update.sh"])
    steps = []
    left = 0.0

    missing = [a for a in RELEASE_APPS if a not in shipped]
    if not missing:
        steps.append(("1.0 updates shipped", OK, "done", ", ".join(RELEASE_APPS)))
    else:
        busy = rc_ship == 0
        if busy and shipping and st.get("app") in missing:
            done_part = max(0, time.time() - st.get("started", time.time()))
            left += max(60, per_app - done_part) + per_app * (len(missing) - 1)
        else:
            left += per_app * len(missing)
        steps.append(("1.0 updates shipped", WARN if busy else IDLE,
                      "shipping" if busy else "waiting",
                      f"still to do: {', '.join(missing)} (~{per_app / 60:.0f} min each)"))

    signed = os.path.exists(os.path.join(rel["_dir"], "SHA256SUMS.asc"))
    steps.append(("Release files signed", OK if signed else IDLE, "done" if signed else "waiting",
                  f"{iso}, {size / 1e9:.2f} GB, sha256 {rel.get('sha256', '')[:12]}…"))
    if not signed:
        left += 300

    url = rel.get("urls", {}).get("r2", "")
    code, length = head(url) if url else (0, 0)
    up_busy = run(["pgrep", "-f", "publish-r2 all"])[0] == 0
    on_r2 = code == 200 and (not size or length == size)
    iso_min = size / (UPLOAD_MBPS * 1e6) / 60 if size else 10
    steps.append(("ISO on dl.slateinside.com", OK if on_r2 else WARN if up_busy else IDLE,
                  "live" if on_r2 else "uploading" if up_busy else "waiting",
                  url + ("" if on_r2 else f"  (~{iso_min:.0f} min upload)")))
    if not on_r2:
        left += iso_min * 60

    rc, out = run([GH, "release", "view", f"v{ver}", "-R", "Slate-Inside/releases", "--json", "assets"])
    gh_ok = False
    if rc == 0:
        try:
            have = {a["name"]: a for a in json.loads(out).get("assets", [])}
            # every part fully there, at its size: a release appears before its files finish
            gh_ok = bool(rel.get("parts")) and all(
                have.get(p["name"], {}).get("size") == p["size"]
                and have.get(p["name"], {}).get("state", "uploaded") == "uploaded"
                for p in rel["parts"]) and "SHA256SUMS" in have
        except (ValueError, KeyError, TypeError):
            pass
    gh_busy = run(["pgrep", "-f", "gh release (create|upload)"])[0] == 0
    steps.append(("GitHub release (backup download)", OK if gh_ok else WARN if gh_busy else IDLE,
                  "live" if gh_ok else "uploading" if gh_busy else "waiting",
                  f"github.com/Slate-Inside/releases/releases/tag/v{ver}"))
    if not gh_ok:
        left += iso_min * 60 * 1.3

    code, _, body = http("https://www.slateinside.com/en/download/")
    page_ok = code == 200 and iso.encode() in body
    steps.append(("Download page on slateinside.com", OK if page_ok else IDLE,
                  "live" if page_ok else "waiting", "www.slateinside.com/en/download/"))
    if not page_ok:
        left += 240

    return {"version": ver, "title": rel.get("title", ver), "steps": steps, "left": left, "size": size,
            "live": all(s[1] == OK for s in steps)}


def tx_bytes():
    """Bytes this laptop has sent, all interfaces but loopback (no root needed)."""
    total = 0
    try:
        with open("/proc/net/dev") as f:
            for line in f.readlines()[2:]:
                name, _, rest = line.partition(":")
                if name.strip() != "lo":
                    total += int(rest.split()[8])
    except (OSError, ValueError, IndexError):
        pass
    return total


def upload_target():
    """Which release upload is running now, if any."""
    if run(["pgrep", "-f", r"rclone copyto .*\.iso"], timeout=3)[0] == 0:
        return "dl.slateinside.com"
    if run(["pgrep", "-f", "gh release (create|upload)"], timeout=3)[0] == 0:
        return "GitHub release"
    return None

# ------------------------------------------------------------- widgets
class StatusList(Gtk.Box):
    """Rows of  ● name  state  detail, replaced as a whole on each refresh."""

    def __init__(self, title, hint=""):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        head = Gtk.Label(xalign=0)
        head.set_markup(f"<b>{esc(title)}</b>" + (f"  <span alpha='65%'>{esc(hint)}</span>" if hint else ""))
        self.pack_start(head, False, False, 0)
        self.grid = Gtk.Grid(column_spacing=14, row_spacing=6)
        self.pack_start(self.grid, False, False, 0)
        self.set_rows([("…", IDLE, "checking", "")])

    def set_rows(self, rows):
        for c in self.grid.get_children():
            self.grid.remove(c)
        for i, (name, colour, state, detail) in enumerate(rows):
            a = Gtk.Label(xalign=0)
            a.set_markup(f"{dot(colour)}  {esc(name)}")
            b = Gtk.Label(xalign=0)
            b.set_markup(f"<b>{esc(state)}</b>")
            c = Gtk.Label(xalign=0, selectable=True)
            c.set_markup(f"<span alpha='65%'>{esc(detail)}</span>")
            c.set_ellipsize(Pango.EllipsizeMode.END)
            c.set_hexpand(True)
            self.grid.attach(a, 0, i, 1, 1)
            self.grid.attach(b, 1, i, 1, 1)
            self.grid.attach(c, 2, i, 1, 1)
        self.grid.show_all()


def scrolled(child):
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    box.set_border_width(18)
    for c in child:
        box.pack_start(c, False, False, 0)
    sw.add(box)
    return sw


# ------------------------------------------------------------- the pages
class ConsolePages:
    """Adds its pages to the build app's stack and keeps them current."""

    def __init__(self, stack):
        self.stack = stack
        self.lock = threading.Lock()
        self.busy = False

        # Updates
        self.ship_head = Gtk.Label(xalign=0)
        self.ship_head.set_line_wrap(True)
        self.ship_bar = Gtk.ProgressBar(show_text=True)
        self.ship_log = Gtk.Label(xalign=0, selectable=True)
        self.ship_log.get_style_context().add_class("dim")
        self.ship_log.set_line_wrap(True)
        self.ship_hist = StatusList("Updates shipped", "newest first")
        self.channels = StatusList("Update channels", "what installed PCs get, from /srv/publish/apt")
        how = Gtk.Label(xalign=0, selectable=True)
        how.set_markup("<span alpha='70%'>Ship an update:  <tt>slate-tools/ship-update.sh &lt;app&gt; \"what changed\"</tt></span>")
        cur = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        cur.pack_start(self._title("Update in progress"), False, False, 0)
        for w in (self.ship_head, self.ship_bar, self.ship_log, how):
            cur.pack_start(w, False, False, 0)
        stack.add_titled(scrolled([cur, self.channels, self.ship_hist]), "updates", "Updates")

        # Release
        self.rel_head = Gtk.Label(xalign=0)
        self.rel_head.get_style_context().add_class("big")
        self.rel_eta = Gtk.Label(xalign=0)
        self.rel_bar = Gtk.ProgressBar(show_text=True)
        self.rel_steps = StatusList("Steps", "each one checked for real every minute")
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.up_label = Gtk.Label(xalign=0)
        self.up_bar = Gtk.ProgressBar(show_text=True)
        for w in (self.rel_head, self.rel_eta, self.rel_bar, self.up_label, self.up_bar):
            top.pack_start(w, False, False, 0)
        self.upload = None          # {"target", "t0", "tx0", "size", "samples"}
        self.release_size = 0
        stack.add_titled(scrolled([top, self.rel_steps]), "release", "Release")
        self.rel_head.set_text("Release")
        self.rel_eta.set_text("checking…")

        # Services
        self.services = StatusList("Services on this laptop", "refreshed every minute")
        stack.add_titled(scrolled([self.services]), "services", "Services")

        # Website and mirrors
        self.web = StatusList("Online", "checked from this laptop every minute")
        stack.add_titled(scrolled([self.web]), "online", "Website & mirrors")

        # Repos
        self.repos = StatusList("Source repos", "Desktop/SlateOS, against what was last fetched")
        stack.add_titled(scrolled([self.repos]), "repos", "Repos")

        # Activity
        self.activity = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.vault = Gtk.Label(xalign=0, selectable=True)
        self.vault.set_line_wrap(True)
        self.vault.get_style_context().add_class("dim")
        stack.add_titled(scrolled([self._title("Everything sent to the phone"), self.activity,
                                   self._title("Today in the vault log"), self.vault]),
                         "activity", "Activity")

        self.data = {}
        self.refresh_local()
        self.refresh_slow()
        GLib.timeout_add(2000, self.refresh_local)
        GLib.timeout_add_seconds(60, self.refresh_slow)

    @staticmethod
    def _title(text):
        lab = Gtk.Label(xalign=0)
        lab.set_markup(f"<b>{esc(text)}</b>")
        return lab

    def refresh_upload(self):
        """The ISO upload: bytes sent since it began, speed, time left."""
        target = upload_target()
        if not target:
            self.upload = None
            self.up_label.hide()
            self.up_bar.hide()
            return
        now, tx = time.time(), tx_bytes()
        if not self.upload or self.upload["target"] != target:
            # where the upload began: written by publish-release.sh, or by the
            # first console that saw it, so a restarted console keeps the count
            mark = os.path.join(STATE, "upload.json")
            try:
                with open(mark) as f:
                    m = json.load(f)
                if m.get("target") != target or now - m.get("t0", 0) > 6 * 3600:
                    raise ValueError
            except (OSError, ValueError):
                m = {"target": target, "t0": now, "tx0": tx, "size": self.release_size or 3e9}
                try:
                    with open(mark, "w") as f:
                        json.dump(m, f)
                except OSError:
                    pass
            self.upload = dict(m, samples=[])
        u = self.upload
        u["samples"] = [x for x in u["samples"] if now - x[0] < 15] + [(now, tx)]
        sent = max(0, tx - u["tx0"])
        t_old, tx_old = u["samples"][0]
        rate = (tx - tx_old) / (now - t_old) if now - t_old > 1 else 0
        frac = min(0.99, sent / u["size"]) if u["size"] else 0
        if rate < 50000 and sent < 5e6:
            text = "getting ready (reading the file)"
        else:
            left = (u["size"] - sent) / rate if rate > 0 else 0
            text = (f"{sent / 1e9:.2f} of {u['size'] / 1e9:.2f} GB · {rate / 1e6:.1f} MB/s · "
                    + (f"about {left / 60:.0f} min left" if left >= 60 else f"{left:.0f} s left"))
        self.up_label.set_markup(f"<b>Uploading the ISO to {esc(target)}</b>  "
                                 f"<span alpha='65%'>measured from what this laptop sends, since the console saw it start</span>")
        self.up_bar.set_fraction(frac)
        self.up_bar.set_text(text)
        self.up_label.show()
        self.up_bar.show()

    # every 2 s: files on this disk only
    def refresh_local(self):
        self.refresh_upload()
        st, hist = read_ship()
        steps = ["version", "build", "packages", "sign", "upload", "mirror", "commit", "done"]
        if st and st.get("state") == "running":
            i = steps.index(st["step"]) if st.get("step") in steps else 0
            self.ship_head.set_markup(
                f"{dot(WARN)}  <b>{esc(st.get('app'))} {esc(st.get('version'))}</b>: {esc(st.get('message'))}\n"
                f"<span alpha='70%'>step: {esc(st.get('label', st.get('step')))} · started {ago(st.get('started'))}"
                f" · channels: {esc(st.get('channels'))}</span>")
            tail = ""
            try:
                with open(st.get("log", ""), "rb") as f:
                    f.seek(0, 2)
                    f.seek(max(0, f.tell() - 200000))
                    lines = f.read().decode("utf-8", "replace").splitlines()
                tail = "\n".join(lines[-6:])
            except OSError:
                lines = []
            frac, text = i / (len(steps) - 1), f"step {i + 1} of {len(steps) - 1}"
            if st.get("step") == "build":
                # compiling shows "[ 42%]"; the tests show "12/40 Test" or pytest's "[ 30%]"
                pct, phase = None, "compiling"
                for line in reversed(lines):
                    m = re.match(r"^\s*(\d+)/(\d+) Test", line)
                    if m:
                        pct, phase = 100 * int(m.group(1)) // int(m.group(2)), "testing"
                        break
                    m = re.match(r"^\[ *(\d+)%\]", line)
                    if m:
                        pct = int(m.group(1))
                        break
                if pct is not None:
                    frac += pct / 100 / (len(steps) - 1)
                    text += f" · {phase} {pct}%"
            self.ship_bar.set_fraction(min(1.0, frac))
            self.ship_bar.set_text(text)
            self.ship_bar.show()
            self.ship_log.set_text(tail.strip()[-900:])
        else:
            last = st or {}
            if last:
                colour = OK if last.get("state") == "done" else BAD if last.get("state") == "failed" else IDLE
                self.ship_head.set_markup(
                    f"{dot(colour)}  Nothing shipping now. Last: <b>{esc(last.get('app'))} {esc(last.get('version'))}</b>"
                    f" {esc(last.get('state'))} {ago(last.get('ended') or last.get('started'))}"
                    + (f"\n<span foreground='{BAD}'>{esc(last.get('error'))}</span>" if last.get("error") else ""))
            else:
                self.ship_head.set_markup(f"{dot(IDLE)}  Nothing shipping now.")
            self.ship_bar.hide()
            self.ship_log.set_text("")
        self.ship_hist.set_rows([
            (f"{h.get('app')} {h.get('version')}", OK if h.get("state") == "done" else BAD,
             h.get("state", ""), f"{ago(h.get('ended'))} · {h.get('channels')} · {h.get('message')}")
            for h in hist] or [("none yet", IDLE, "", "")])

        for c in self.activity.get_children():
            self.activity.remove(c)
        for t, title, msg, prio in read_activity(150):
            lab = Gtk.Label(xalign=0)
            lab.set_line_wrap(True)
            colour = BAD if prio == "5" else WARN if prio == "4" else IDLE
            lab.set_markup(f"<span alpha='65%'>{time.strftime('%a %H:%M', time.localtime(t))}</span>  "
                           f"{dot(colour)} <b>{esc(title)}</b>  {esc(msg)}")
            self.activity.add(lab)
        if not self.activity.get_children():
            self.activity.add(Gtk.Label(label="Nothing yet: pushes are listed here from now on.", xalign=0))
        self.activity.show_all()
        today = os.path.join(VAULT_LOG, time.strftime("%Y-%m-%d") + ".md")
        try:
            with open(today, errors="replace") as f:
                lines = [x.rstrip() for x in f if x.startswith("- ")][-25:]
            self.vault.set_text("\n".join(reversed(lines)) or "(empty)")
        except OSError:
            self.vault.set_text("(no log for today yet)")
        return True

    # every minute: network, systemd, git, on a worker thread
    def refresh_slow(self):
        if self.busy:
            return True
        self.busy = True

        def work():
            data = {}
            for key, fn in (("services", collect_services), ("channels", collect_channels),
                            ("repos", collect_repos), ("web", collect_web), ("release", collect_release)):
                try:
                    data[key] = fn()
                except Exception as e:  # a page shows the error instead of the console dying
                    data[key] = [("error", BAD, type(e).__name__, str(e)[:120])]
            GLib.idle_add(self.show_slow, data)

        threading.Thread(target=work, daemon=True).start()
        return True

    def show_slow(self, data):
        self.busy = False
        self.services.set_rows(data["services"])
        self.channels.set_rows(data["channels"])
        self.repos.set_rows(data["repos"])
        self.web.set_rows(data["web"])
        rel = data.get("release")
        if isinstance(rel, dict):
            self.release_size = rel.get("size", 0)
            done = sum(1 for x in rel["steps"] if x[1] == OK)
            self.rel_head.set_text(f"{rel['title']}: " + ("live 🎉" if rel["live"] else "on its way"))
            if rel["live"]:
                self.rel_eta.set_markup(f"{dot(OK)}  Everything is public.")
            else:
                m = int(rel["left"] // 60)
                eta = time.strftime("%H:%M", time.localtime(time.time() + rel["left"]))
                self.rel_eta.set_markup(f"About <b>{m // 60} h {m % 60:02d} min</b> left · live around <b>{eta}</b>"
                                        if m >= 60 else f"About <b>{m} min</b> left · live around <b>{eta}</b>")
            self.rel_bar.set_fraction(done / len(rel["steps"]))
            self.rel_bar.set_text(f"{done} of {len(rel['steps'])} steps")
            self.rel_steps.set_rows(rel["steps"])
        elif rel is None:
            self.rel_head.set_text("No release prepared")
            self.rel_eta.set_text("iso/tools/release-files makes one from a built ISO.")
        else:
            self.rel_steps.set_rows(rel)
        return False

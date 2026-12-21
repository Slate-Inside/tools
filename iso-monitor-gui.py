#!/usr/bin/env python3
"""SlateOS ISO build: the status app.

    iso-monitor-gui.py                 watch the build (running or not)
    iso-monitor-gui.py --start test    ask for the password (system dialog),
                                       start a test build, then watch it
    iso-monitor-gui.py --start full    the same for a full build
    iso-monitor-gui.py --page log      open on a page (overview, log, system,
                                       timeline, isos)

Pages: Overview (progress, steps, estimate, what failed), Build log (search,
filters, colours), This PC (a task manager with history graphs), Timeline (how
long every part took, against the last build), ISO files (checksums, folder).
From the header bar a build can be started, paused, resumed, made gentler on
the PC, or stopped; a small always-on-top window shows the progress while the
main one is closed. Desktop notifications and sounds say when something
happens, and an optional thermal guard pauses the build if the processor gets
too hot. The build itself runs on its own (build-iso-root.sh): closing this
app never stops it.
"""

import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "slateos-iso-build"
TOOLS = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(TOOLS)
WORK = "/var/tmp/slate-build"
STATE = os.environ.get("STATE", os.path.join(WORK, "monitor"))
STATUS = os.path.join(STATE, "status")
LOG = os.path.join(STATE, "build.log")
EVENTS = os.path.join(STATE, "events")
CTRL = os.path.join(WORK, "control")
ISO_OUT = os.path.join(SRC, "iso", "out")
ICON = os.path.join(SRC, "theme", "art", "logo", "slate-logo-source.png")
CONFIG = os.path.expanduser("~/.config/slateos-iso-build.json")
DATA = os.path.expanduser("~/.local/share/slateos-iso-build")
HISTORY = os.path.join(DATA, "history.json")
SEEN = os.path.join(DATA, "seen.json")
SOUNDS = "/usr/share/sounds/freedesktop/stereo"

ACCENT = "#666B77"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PCT = re.compile(r"^\[ *(\d+)%\]")
ERR = re.compile(r"(^|[^a-z_])(error|failed|fatal|cannot|unmet)([^a-z_]|$)", re.I)
WARN = re.compile(r"(^|[^a-z_])(warning|deprecated)([^a-z_]|$)", re.I)
MILESTONE = ("==>", "######## ", ">>> ", "!! ", "[control]")
# iso/build.sh's "==>" steps, in order, with the share of the ISO step each
# is expected to take (sums to 100)
ISO_STEPS = [
    ("Building Slate packages", 45), ("Creating the resolute build tree", 0),
    ("Bootstrapping", 6), ("Setting up apt in the image", 2),
    ("Installing Slate", 25), ("Checking the image", 2),
    ("Gathering the Hyprland", 6), ("Cleaning up", 1), ("Laying out the ISO", 1),
    ("Packing the squashfs", 9), ("Writing ", 3),
]
N_APPS = 10                       # iso/build.sh compiled_sources
DESKTOP_PARTS = ["plasma-workspace", "plasma-desktop", "konsole", "dolphin"]
DESKTOP_SHARE = [55, 20, 10, 15]
ISO_REST_MIN = 66                 # the ISO step after the apps, minutes
DEFAULTS = {"notify": True, "sound": True, "guard": True, "guard_hot": 98,
            "guard_cool": 85, "on_top": False, "mini_on_close": False}


# ------------------------------------------------------------------ helpers
def hms(s):
    s = max(0, int(s))
    if s >= 3600:
        return f"{s // 3600}h {s % 3600 // 60:02d}m"
    if s >= 60:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s}s"


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def read_status():
    st = {}
    try:
        with open(STATUS, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.rstrip("\n").partition("=")
                if re.fullmatch(r"[A-Z][A-Z0-9_]*", k):
                    st[k] = v
    except OSError:
        return None
    return st


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def temp_colour(t):
    if t is None:
        return "#999999"
    if t >= 95:
        return "#d9534f"
    if t >= 85:
        return "#e69138"
    if t >= 70:
        return "#c9b22e"
    return "#3f9b5a"


def esc(s):
    return GLib.markup_escape_text(str(s))


def notify(title, body, urgency="normal", sound=None, cfg=None):
    cfg = cfg if cfg is not None else {}
    if cfg.get("notify", True) and shutil.which("notify-send"):
        args = ["notify-send", "-a", "SlateOS ISO build", "-u", urgency]
        if os.path.exists(ICON):
            args += ["-i", ICON]
        subprocess.Popen(args + [title, body], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if sound and cfg.get("sound", True) and shutil.which("pw-play"):
        path = os.path.join(SOUNDS, sound + ".oga")
        if os.path.exists(path):
            subprocess.Popen(["pw-play", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------------------------ data
class LogFollower:
    """Reads build.log as it grows and keeps what the pages need."""

    def __init__(self):
        self.pos = 0
        self.ino = None
        self.generation = 0
        self.reset()

    def reset(self):
        self.lines = collections.deque(maxlen=20000)
        self.iso_step = -1
        self.iso_step_text = ""
        self.apps = []
        self.app_pct = 0
        self.fetching = None      # "337 MB" while apt fetches the next app's tools
        self.desk_pct = 0
        self.count = 0
        self.errors = 0
        self.warnings = 0
        self.new = []
        self.generation += 1

    def poll(self):
        self.new = []
        try:
            st = os.stat(LOG)
        except OSError:
            return
        if st.st_ino != self.ino or st.st_size < self.pos:
            self.ino, self.pos = st.st_ino, 0
            self.reset()
        if st.st_size == self.pos:
            return
        with open(LOG, "rb") as f:
            f.seek(self.pos)
            data = f.read(8 * 1024 * 1024)
        cut = data.rfind(b"\n")
        if cut < 0:
            return
        data = data[:cut + 1]
        self.pos += len(data)
        for raw in data.decode("utf-8", "replace").splitlines():
            line = ANSI.sub("", raw).split("\r")[-1]
            self.count += 1
            self.lines.append(line)
            self.new.append(line)
            if ERR.search(line):
                self.errors += 1
            elif WARN.search(line):
                self.warnings += 1
            if line.startswith(">>> desktop component"):
                self.desk_pct = 0
            if line.startswith("Need to get ") and self.apps:
                self.fetching = line[len("Need to get "):].split(" of ")[0]
            if "dpkg-buildpackage: info: source package" in line:
                self.apps.append(line.split()[-1])
                self.app_pct = 0
                self.fetching = None
            elif line.startswith("==> Reusing "):        # unchanged since the last build
                self.apps.append(line.split()[2].rstrip(","))
                self.app_pct = 100
            m = PCT.match(line)
            if m:
                self.app_pct = self.desk_pct = int(m.group(1))
            if line.startswith("==>"):
                for i, (name, _) in enumerate(ISO_STEPS):
                    if name in line:
                        self.iso_step = i
                        self.iso_step_text = line[3:].strip()


def read_events():
    out = []
    try:
        with open(EVENTS, encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t", 2)
                if len(parts) == 3 and parts[0].isdigit():
                    out.append((int(parts[0]), parts[1], parts[2]))
    except OSError:
        pass
    return out


def control_alive():
    hb = read(os.path.join(CTRL, "heartbeat"))
    return hb.isdigit() and time.time() - int(hb) < 12


def control_request(word):
    try:
        with open(os.path.join(CTRL, "request"), "w") as f:
            f.write(word + "\n")
        return True
    except OSError:
        return False


def build_running():
    # pretest.sh: the apps compiled and tested one by one before a restart
    return subprocess.run(["pgrep", "-f", "build-iso-root.sh|/pretest.sh"],
                          stdout=subprocess.DEVNULL).returncode == 0


class SystemSampler:
    """What a task manager shows, from /proc and /sys."""

    def __init__(self):
        self.prev_cpu = None
        self.prev_procs = {}
        self.prev_time = None
        self.prev_net = None
        self.prev_disk = None
        self.ticks = os.sysconf("SC_CLK_TCK")
        self.page = os.sysconf("SC_PAGE_SIZE")
        self.ncpu = os.cpu_count() or 1
        self.coretemp = None
        base = "/sys/class/hwmon"
        for h in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            d = os.path.join(base, h)
            if read(os.path.join(d, "name")) in ("coretemp", "k10temp", "zenpower"):
                self.coretemp = d
                break
        self.model = ""
        for line in read("/proc/cpuinfo").splitlines():
            if line.startswith("model name"):
                self.model = line.split(":", 1)[1].strip()
                break

    def cpu(self):
        rows = []
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu"):
                    vals = list(map(int, line.split()[1:9]))
                    rows.append((sum(vals), vals[3] + vals[4]))
        out = []
        if self.prev_cpu and len(self.prev_cpu) == len(rows):
            for (t, i), (pt, pi) in zip(rows, self.prev_cpu):
                dt = t - pt
                out.append(100.0 * (dt - (i - pi)) / dt if dt else 0.0)
        self.prev_cpu = rows
        return (out[0], out[1:]) if out else (0.0, [0.0] * self.ncpu)

    def freq(self):
        fs = []
        for c in range(self.ncpu):
            v = read(f"/sys/devices/system/cpu/cpu{c}/cpufreq/scaling_cur_freq")
            if v.isdigit():
                fs.append(int(v) / 1e6)
        return (sum(fs) / len(fs), max(fs)) if fs else (None, None)

    def temps(self):
        pkg, cores = None, {}
        if self.coretemp:
            for name in sorted(os.listdir(self.coretemp)):
                if name.endswith("_label"):
                    label = read(os.path.join(self.coretemp, name))
                    val = read(os.path.join(self.coretemp, name.replace("_label", "_input")))
                    if not val.isdigit():
                        continue
                    t = int(val) / 1000
                    if label.startswith(("Package", "Tctl", "Tdie")):
                        pkg = t
                    else:
                        cores[label] = t
        if pkg is None:
            v = read("/sys/class/thermal/thermal_zone0/temp")
            if v.lstrip("-").isdigit():
                pkg = int(v) / 1000
        return pkg, cores

    def memory(self):
        mem = {}
        for line in read("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            if v.split():
                mem[k] = int(v.split()[0]) * 1024
        return mem

    def battery(self):
        base = "/sys/class/power_supply"
        if not os.path.isdir(base):
            return None
        for n in sorted(os.listdir(base)):
            d = os.path.join(base, n)
            if read(os.path.join(d, "type")) == "Battery":
                cap = read(os.path.join(d, "capacity"))
                power = read(os.path.join(d, "power_now"))
                return {"cap": int(cap) if cap.isdigit() else 0,
                        "status": read(os.path.join(d, "status")) or "Unknown",
                        "watts": int(power) / 1e6 if power.isdigit() else None}
        return None

    def rates(self):
        """(net down, net up, disk read, disk write) in bytes per second."""
        now = time.time()
        rx = tx = 0
        for line in read("/proc/net/dev").splitlines()[2:]:
            name, _, rest = line.partition(":")
            if name.strip() == "lo":
                continue
            f = rest.split()
            if len(f) >= 9:
                rx += int(f[0])
                tx += int(f[8])
        rd = wr = 0
        for line in read("/proc/diskstats").splitlines():
            f = line.split()
            if len(f) > 9 and re.fullmatch(r"(sd[a-z]+|nvme\d+n\d+|vd[a-z]+|mmcblk\d+)", f[2]):
                rd += int(f[5]) * 512
                wr += int(f[9]) * 512
        out = (0, 0, 0, 0)
        if self.prev_net:
            dt = max(0.001, now - self.prev_net[0])
            out = ((rx - self.prev_net[1]) / dt, (tx - self.prev_net[2]) / dt,
                   (rd - self.prev_disk[0]) / dt, (wr - self.prev_disk[1]) / dt)
        self.prev_net = (now, rx, tx)
        self.prev_disk = (rd, wr)
        return tuple(max(0, x) for x in out)

    def processes(self, top=12):
        now = time.time()
        cur = {}
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open(f"/proc/{pid}/stat") as f:
                    data = f.read()
            except OSError:
                continue
            r = data.rfind(")")
            name = data[data.find("(") + 1:r]
            fields = data[r + 2:].split()
            try:
                cur[pid] = (name, int(fields[11]) + int(fields[12]), int(fields[21]) * self.page,
                            int(fields[16]))
            except (IndexError, ValueError):
                continue
        rows = []
        if self.prev_time:
            dt = max(0.001, now - self.prev_time)
            for pid, (name, t, rss, nice) in cur.items():
                p = self.prev_procs.get(pid)
                if p and p[0] == name:
                    pct = 100.0 * (t - p[1]) / self.ticks / dt
                    if pct > 0.5:
                        rows.append((pct, name, rss, nice, pid))
        self.prev_procs = {pid: (v[0], v[1]) for pid, v in cur.items()}
        self.prev_time = now
        rows.sort(reverse=True)
        return rows[:top]


# ------------------------------------------------------------------ widgets
class Graph(Gtk.DrawingArea):
    """A history line graph, filled under the line, newest on the right."""

    def __init__(self, title, unit, colour, maximum=None, points=300, height=70, second=None):
        super().__init__()
        self.title, self.unit, self.maximum = title, unit, maximum
        self.colour = Gdk.RGBA()
        self.colour.parse(colour)
        self.second_colour = None
        if second:
            self.second_colour = Gdk.RGBA()
            self.second_colour.parse(second)
        self.data = collections.deque(maxlen=points)
        self.data2 = collections.deque(maxlen=points)
        self.points = points
        self.set_size_request(160, height)
        self.connect("draw", self.on_draw)
        self.fmt = lambda v: f"{v:.0f}{unit}"

    def push(self, v, v2=None):
        self.data.append(v)
        if v2 is not None:
            self.data2.append(v2)
        self.queue_draw()

    def on_draw(self, _widget, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        fg = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.06)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.10)
        cr.set_line_width(1)
        for i in range(1, 4):
            y = int(h * i / 4) + 0.5
            cr.move_to(0, y)
            cr.line_to(w, y)
        cr.stroke()
        top = self.maximum or max([1e-9] + list(self.data) + list(self.data2)) * 1.15
        step = w / max(1, self.points - 1)
        for series, col in ((self.data2, self.second_colour), (self.data, self.colour)):
            if len(series) < 2 or col is None:
                continue
            x0 = w - (len(series) - 1) * step
            pts = [(x0 + i * step, h - min(1, v / top) * (h - 4)) for i, v in enumerate(series)]
            cr.move_to(pts[0][0], h)
            for x, y in pts:
                cr.line_to(x, y)
            cr.line_to(pts[-1][0], h)
            cr.close_path()
            cr.set_source_rgba(col.red, col.green, col.blue, 0.22)
            cr.fill()
            cr.move_to(*pts[0])
            for x, y in pts[1:]:
                cr.line_to(x, y)
            cr.set_source_rgba(col.red, col.green, col.blue, 0.95)
            cr.set_line_width(1.6)
            cr.stroke()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.85)
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(11)
        cr.move_to(6, 14)
        cur = self.fmt(self.data[-1]) if self.data else "-"
        if self.data2:
            cur += "  /  " + self.fmt(self.data2[-1])
        cr.show_text(f"{self.title}   {cur}")
        return False


class Timeline(Gtk.DrawingArea):
    """The build's steps as bars along time (a Gantt chart)."""

    def __init__(self):
        super().__init__()
        self.rows = []      # (label, start, end or None, colour)
        self.set_size_request(400, 60)
        self.connect("draw", self.on_draw)

    def set_rows(self, rows):
        self.rows = rows
        self.set_size_request(400, 24 + 24 * max(1, len(rows)))
        self.queue_draw()

    def on_draw(self, _widget, cr):
        w = self.get_allocated_width()
        fg = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        cr.set_font_size(11.5)
        if not self.rows:
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.6)
            cr.move_to(10, 24)
            cr.show_text("The timeline fills in as the build reaches each step.")
            return False
        now = time.time()
        t0 = min(r[1] for r in self.rows)
        t1 = max((r[2] or now) for r in self.rows)
        span = max(60, t1 - t0)
        label_w = 300
        bar_w = max(50, w - label_w - 90)
        for i, (label, s, e, colour) in enumerate(self.rows):
            y = 8 + i * 24
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.9)
            cr.move_to(6, y + 13)
            cr.show_text(label if len(label) <= 44 else label[:43] + "…")
            x = label_w + (s - t0) / span * bar_w
            ww = max(2, ((e or now) - s) / span * bar_w)
            c = Gdk.RGBA()
            c.parse(colour)
            cr.set_source_rgba(c.red, c.green, c.blue, 0.9 if e else 0.55)
            cr.rectangle(x, y + 2, ww, 15)
            cr.fill()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.75)
            cr.move_to(min(x + ww + 6, w - 70), y + 13)
            cr.show_text(hms((e or now) - s) + ("" if e else " …"))
        return False


def section(text):
    lab = Gtk.Label(label=text, xalign=0)
    lab.get_style_context().add_class("section")
    return lab


def meter(parent, name, width=7, value_chars=20):
    row = Gtk.Box(spacing=8)
    lab = Gtk.Label(label=name, xalign=0)
    lab.set_width_chars(width)
    bar = Gtk.LevelBar(min_value=0, max_value=100)
    bar.set_valign(Gtk.Align.CENTER)
    for off in ("low", "high", "full"):
        bar.remove_offset_value(off)
    val = Gtk.Label(label="", xalign=1)
    val.set_width_chars(value_chars)
    row.pack_start(lab, False, False, 0)
    row.pack_start(bar, True, True, 0)
    row.pack_start(val, False, False, 0)
    parent.pack_start(row, False, False, 0)
    return bar, val


# ------------------------------------------------------------------ the app
class App:
    def __init__(self):
        self.cfg = dict(DEFAULTS, **load_json(CONFIG, {}))
        self.history = load_json(HISTORY, [])
        self.seen = load_json(SEEN, {})
        self.log = LogFollower()
        self.sys = SystemSampler()
        self.sys.cpu()
        self.sys.processes()
        self.sys.rates()
        self.last = {}
        self.hot_since = None
        self.cool_since = None
        self.guard_paused = False
        self.rendered_key = None
        self.mini = None
        self.saved_history_for = None
        self.cur_temp = None
        self.bat = None
        self.peak = 0
        self.times = {}

        self.win = Gtk.Window(title="Slate Console")
        self.win.set_default_size(1280, 820)
        if os.path.exists(ICON):
            try:
                self.win.set_icon_from_file(ICON)
            except GLib.Error:
                pass
        self.win.connect("delete-event", self.on_close)
        self.win.set_keep_above(self.cfg["on_top"])
        self.style()
        self.build_header()

        body = Gtk.Box()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        side = Gtk.StackSidebar(stack=self.stack)
        side.set_size_request(160, -1)
        body.pack_start(side, False, False, 0)
        body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        body.pack_start(self.stack, True, True, 0)
        self.win.add(body)

        self.stack.add_titled(self.page_overview(), "overview", "ISO build")
        self.stack.add_titled(self.page_log(), "log", "Build log")
        self.stack.add_titled(self.page_system(), "system", "This PC")
        self.stack.add_titled(self.page_timeline(), "timeline", "Timeline")
        self.stack.add_titled(self.page_isos(), "isos", "ISO files")
        # the rest of Slate: updates, services, website and mirrors, repos, activity
        sys.path.insert(0, TOOLS)
        import console_pages
        self.console = console_pages.ConsolePages(self.stack)
        self.shortcuts()

        self.win.show_all()
        self.fail_card.hide()
        self.done_card.hide()
        self.tick()
        GLib.timeout_add(2000, self.tick)

    # ---------------------------------------------------------------- look
    def style(self):
        css = Gtk.CssProvider()
        css.load_from_data(f"""
            progressbar trough {{ min-height: 20px; border-radius: 6px; }}
            progressbar progress {{ min-height: 20px; border-radius: 6px;
                background-color: {ACCENT}; background-image: none; border: none; }}
            progressbar.thin trough, progressbar.thin progress {{ min-height: 6px; }}
            levelbar block.filled {{ background-color: {ACCENT}; }}
            levelbar trough {{ min-height: 8px; }}
            .big {{ font-size: 20px; font-weight: bold; }}
            .huge {{ font-size: 34px; font-weight: bold; }}
            .section {{ font-weight: bold; font-size: 13px; margin-top: 8px; }}
            .dim {{ opacity: 0.7; }}
            .card {{ border-radius: 10px; padding: 12px; }}
            .plaincard {{ background-color: alpha(currentColor, 0.06); }}
            .failcard {{ background-color: alpha(#c94a4a, 0.15); }}
            .donecard {{ background-color: alpha(#3f9b5a, 0.15); }}
            .pill {{ border-radius: 999px; padding: 2px 14px; font-weight: bold; }}
            .run {{ background-color: alpha(#c99a2e, 0.25); }}
            .ok {{ background-color: alpha(#3f9b5a, 0.30); }}
            .bad {{ background-color: alpha(#c94a4a, 0.30); }}
            .idle {{ background-color: alpha(currentColor, 0.12); }}
            .pause {{ background-color: alpha(#4a7cc9, 0.30); }}
        """.encode())
        Gtk.StyleContext.add_provider_for_screen(
            self.win.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def build_header(self):
        hb = Gtk.HeaderBar(show_close_button=True)
        hb.set_title("Slate Console")
        self.hb = hb
        if os.path.exists(ICON):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(ICON, 24, 24, True)
                hb.pack_start(Gtk.Image.new_from_pixbuf(pb))
            except GLib.Error:
                pass

        start_menu = Gtk.Menu()
        for label, mode in (("Test build  (no Windows programs or gaming)", "test"),
                            ("Full build  (everything; needs Wine and Proton built)", "full")):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _w, m=mode: self.start_build(m))
            start_menu.append(it)
        start_menu.show_all()
        self.start_btn = Gtk.MenuButton(label="Start build", popup=start_menu)
        self.start_btn.get_style_context().add_class("suggested-action")
        self.start_btn.set_tooltip_text("Start a new build (asks for your password)")
        hb.pack_start(self.start_btn)

        self.pause_btn = Gtk.Button(label="Pause")
        self.pause_btn.connect("clicked", self.on_pause)
        hb.pack_start(self.pause_btn)
        self.gentle_btn = Gtk.ToggleButton(label="Gentle mode")
        self.gentle_handler = self.gentle_btn.connect("toggled", self.on_gentle)
        hb.pack_start(self.gentle_btn)
        self.stop_btn = Gtk.Button(label="Stop")
        self.stop_btn.get_style_context().add_class("destructive-action")
        self.stop_btn.connect("clicked", self.on_stop)
        hb.pack_start(self.stop_btn)

        menu = Gtk.Menu()

        def toggle(label, key, cb=None):
            it = Gtk.CheckMenuItem(label=label)
            it.set_active(bool(self.cfg[key]))

            def changed(w):
                self.cfg[key] = w.get_active()
                save_json(CONFIG, self.cfg)
                if cb:
                    cb()
            it.connect("toggled", changed)
            menu.append(it)

        toggle("Desktop notifications", "notify")
        toggle("Sounds", "sound")
        toggle(f"Thermal guard  (pause at {self.cfg['guard_hot']} °C, resume at {self.cfg['guard_cool']} °C)",
               "guard")
        toggle("Keep this window on top", "on_top", lambda: self.win.set_keep_above(self.cfg["on_top"]))
        toggle("Closing this window leaves the mini window", "mini_on_close")
        menu.append(Gtk.SeparatorMenuItem())
        for label, cb in (("Mini window  (Ctrl+M)", lambda *_: self.toggle_mini()),
                          ("Open the build folder", lambda *_: self.open_path(WORK)),
                          ("Open the full log", lambda *_: self.open_path(LOG)),
                          ("Keyboard shortcuts", lambda *_: self.show_shortcuts()),
                          ("About", lambda *_: self.about())):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", cb)
            menu.append(it)
        menu.show_all()
        mb = Gtk.MenuButton(popup=menu)
        mb.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        hb.pack_end(mb)
        mini = Gtk.Button()
        mini.set_image(Gtk.Image.new_from_icon_name("view-restore-symbolic", Gtk.IconSize.BUTTON))
        mini.set_tooltip_text("Mini window (Ctrl+M)")
        mini.connect("clicked", lambda *_: self.toggle_mini())
        hb.pack_end(mini)
        self.win.set_titlebar(hb)

    # ---------------------------------------------------------------- pages
    def page_overview(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(18)

        top = Gtk.Box(spacing=12)
        self.ov_title = Gtk.Label(label="SlateOS ISO build", xalign=0)
        self.ov_title.get_style_context().add_class("big")
        top.pack_start(self.ov_title, True, True, 0)
        self.pill = Gtk.Label(label="WAITING")
        for c in ("pill", "idle"):
            self.pill.get_style_context().add_class(c)
        top.pack_end(self.pill, False, False, 0)
        box.pack_start(top, False, False, 0)

        row = Gtk.Box(spacing=14)
        self.bar = Gtk.ProgressBar()
        self.bar.set_valign(Gtk.Align.CENTER)
        row.pack_start(self.bar, True, True, 0)
        self.pct = Gtk.Label(label="0%")
        self.pct.get_style_context().add_class("huge")
        self.pct.set_width_chars(5)
        row.pack_end(self.pct, False, False, 0)
        box.pack_start(row, False, False, 0)

        self.eta = Gtk.Label(label="", xalign=0)
        self.eta.set_use_markup(True)
        self.eta.set_line_wrap(True)
        box.pack_start(self.eta, False, False, 0)

        cols = Gtk.Box(spacing=24)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.pack_start(section("Steps"), False, False, 0)
        self.steps_grid = Gtk.Grid(column_spacing=14, row_spacing=5)
        left.pack_start(self.steps_grid, False, False, 0)
        self.step_widgets = []
        cols.pack_start(left, True, True, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right.pack_start(section("Right now"), False, False, 0)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for c in ("card", "plaincard"):
            card.get_style_context().add_class(c)
        self.now = Gtk.Label(label="", xalign=0)
        self.now.set_use_markup(True)
        self.now.set_line_wrap(True)
        self.now.set_selectable(True)
        card.pack_start(self.now, False, False, 0)
        self.sub_bar = Gtk.ProgressBar()
        self.sub_bar.get_style_context().add_class("thin")
        card.pack_start(self.sub_bar, False, False, 0)
        self.sub_lab = Gtk.Label(label="", xalign=0)
        self.sub_lab.get_style_context().add_class("dim")
        card.pack_start(self.sub_lab, False, False, 0)
        right.pack_start(card, False, False, 0)
        self.quick = Gtk.Label(label="", xalign=0)
        self.quick.set_use_markup(True)
        self.quick.set_line_wrap(True)
        right.pack_start(self.quick, False, False, 0)
        cols.pack_start(right, True, True, 0)
        box.pack_start(cols, False, False, 0)

        graphs = Gtk.Box(spacing=10, homogeneous=True)
        self.g_cpu_small = Graph("CPU", "%", "#7d8fb3", 100)
        self.g_temp_small = Graph("Temperature", " °C", "#e69138", 105)
        self.g_ram_small = Graph("Memory", "%", "#8fa88f", 100)
        for g in (self.g_cpu_small, self.g_temp_small, self.g_ram_small):
            graphs.pack_start(g, True, True, 0)
        box.pack_start(graphs, False, False, 4)

        self.fail_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for c in ("card", "failcard"):
            self.fail_card.get_style_context().add_class(c)
        self.fail_title = Gtk.Label(xalign=0)
        self.fail_title.set_use_markup(True)
        self.fail_title.set_line_wrap(True)
        self.fail_card.pack_start(self.fail_title, False, False, 0)
        sw = Gtk.ScrolledWindow()
        sw.set_min_content_height(150)
        self.fail_view = Gtk.TextView(editable=False, monospace=True)
        self.fail_view.set_wrap_mode(Gtk.WrapMode.CHAR)
        sw.add(self.fail_view)
        self.fail_card.pack_start(sw, True, True, 0)
        fb = Gtk.Box(spacing=8)
        for label, cb in (("Copy a failure report", self.copy_report),
                          ("Show the problems in the log", lambda *_: self.jump_to_errors())):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            fb.pack_start(b, False, False, 0)
        b = Gtk.Button(label="Start the test build again")
        b.get_style_context().add_class("suggested-action")
        b.connect("clicked", lambda *_: self.start_build("test"))
        fb.pack_end(b, False, False, 0)
        self.fail_card.pack_start(fb, False, False, 0)
        box.pack_start(self.fail_card, True, True, 0)

        self.done_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for c in ("card", "donecard"):
            self.done_card.get_style_context().add_class(c)
        self.done_title = Gtk.Label(xalign=0)
        self.done_title.set_use_markup(True)
        self.done_title.set_line_wrap(True)
        self.done_title.set_selectable(True)
        self.done_card.pack_start(self.done_title, False, False, 0)
        db = Gtk.Box(spacing=8)
        for label, cb in (("Open the ISO folder", lambda *_: self.open_path(ISO_OUT)),
                          ("ISO files and checksums", lambda *_: self.stack.set_visible_child_name("isos"))):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            db.pack_start(b, False, False, 0)
        self.done_card.pack_start(db, False, False, 0)
        box.pack_start(self.done_card, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.add(box)
        return scroll

    def page_log(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(12)
        bar = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry(placeholder_text="Search the log  (Ctrl+F)")
        self.search.set_width_chars(34)
        self.search.connect("search-changed", lambda *_: self.render_log(force=True))
        bar.pack_start(self.search, False, False, 0)
        self.filter = Gtk.ComboBoxText()
        for key, label in (("all", "All lines"), ("problems", "Errors and warnings"),
                           ("errors", "Errors only"), ("milestones", "Milestones only")):
            self.filter.append(key, label)
        self.filter.set_active_id("all")
        self.filter.connect("changed", lambda *_: self.render_log(force=True))
        bar.pack_start(self.filter, False, False, 0)
        self.follow = Gtk.CheckButton(label="Follow new lines")
        self.follow.set_active(True)
        bar.pack_start(self.follow, False, False, 0)
        self.wrap = Gtk.CheckButton(label="Wrap long lines")
        self.wrap.set_active(True)
        bar.pack_start(self.wrap, False, False, 0)
        for label, cb in (("Copy what is shown", self.copy_log),
                          ("Open the full log", lambda *_: self.open_path(LOG))):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            bar.pack_end(b, False, False, 0)
        box.pack_start(bar, False, False, 0)
        self.log_info = Gtk.Label(xalign=0)
        self.log_info.get_style_context().add_class("dim")
        box.pack_start(self.log_info, False, False, 0)

        sw = Gtk.ScrolledWindow()
        self.log_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.CHAR)
        self.wrap.connect("toggled", lambda w: self.log_view.set_wrap_mode(
            Gtk.WrapMode.CHAR if w.get_active() else Gtk.WrapMode.NONE))
        self.log_buf = self.log_view.get_buffer()
        for name, props in (("error", {"foreground": "#e06c6c", "weight": Pango.Weight.BOLD}),
                            ("warn", {"foreground": "#d9b44a"}),
                            ("mile", {"foreground": "#a9b8d6", "weight": Pango.Weight.BOLD}),
                            ("ctl", {"foreground": "#6fa8dc", "weight": Pango.Weight.BOLD}),
                            ("hit", {"background": "#6b7080"})):
            self.log_buf.create_tag(name, **props)
        sw.add(self.log_view)
        self.log_sw = sw
        box.pack_start(sw, True, True, 0)
        return box

    def page_system(self):
        outer = Gtk.Box(spacing=18)
        outer.set_border_width(16)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        t = Gtk.Label(label="This PC", xalign=0)
        t.get_style_context().add_class("big")
        left.pack_start(t, False, False, 0)
        sub = Gtk.Label(label=f"{self.sys.model}  ·  {self.sys.ncpu} threads", xalign=0)
        sub.get_style_context().add_class("dim")
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        left.pack_start(sub, False, False, 0)
        self.uptime = Gtk.Label(xalign=0)
        self.uptime.get_style_context().add_class("dim")
        left.pack_start(self.uptime, False, False, 0)

        left.pack_start(section("Processor"), False, False, 0)
        self.cpu_bar, self.cpu_val = meter(left, "Total")
        self.freq = Gtk.Label(xalign=0)
        self.freq.get_style_context().add_class("dim")
        left.pack_start(self.freq, False, False, 0)
        self.core_rows = [meter(left, f"Core {i}") for i in range(self.sys.ncpu)]

        left.pack_start(section("Temperature"), False, False, 0)
        self.temp_lab = Gtk.Label(xalign=0)
        self.temp_lab.set_use_markup(True)
        self.temp_lab.set_line_wrap(True)
        left.pack_start(self.temp_lab, False, False, 0)
        self.temp_grid = Gtk.Grid(column_spacing=18, row_spacing=2)
        self.temp_cells = {}
        left.pack_start(self.temp_grid, False, False, 0)
        self.temp_peak = Gtk.Label(xalign=0)
        self.temp_peak.get_style_context().add_class("dim")
        left.pack_start(self.temp_peak, False, False, 0)

        left.pack_start(section("Memory, disk and power"), False, False, 0)
        self.ram_bar, self.ram_val = meter(left, "RAM")
        self.swap_bar, self.swap_val = meter(left, "Swap")
        self.disk_bar, self.disk_val = meter(left, "Disk")
        self.bat_bar, self.bat_val = meter(left, "Battery")
        self.bat_note = Gtk.Label(xalign=0)
        self.bat_note.set_use_markup(True)
        self.bat_note.set_line_wrap(True)
        left.pack_start(self.bat_note, False, False, 0)
        self.io_lab = Gtk.Label(xalign=0)
        self.io_lab.get_style_context().add_class("dim")
        self.io_lab.set_line_wrap(True)
        left.pack_start(self.io_lab, False, False, 0)
        self.build_disk = Gtk.Label(xalign=0)
        self.build_disk.get_style_context().add_class("dim")
        self.build_disk.set_line_wrap(True)
        left.pack_start(self.build_disk, False, False, 0)
        lscroll = Gtk.ScrolledWindow()
        lscroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        lscroll.add(left)
        lscroll.set_size_request(430, -1)
        outer.pack_start(lscroll, False, False, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.pack_start(section("The last 10 minutes"), False, False, 0)
        self.g_cpu = Graph("CPU", "%", "#7d8fb3", 100, height=80)
        self.g_temp = Graph("Processor temperature", " °C", "#e69138", 105, height=80)
        self.g_mem = Graph("RAM / swap", " GB", "#8fa88f", None, height=80, second="#b38f7d")
        self.g_mem.fmt = lambda v: f"{v:.1f} GB"
        self.g_net = Graph("Network down / up", "", "#6fa8dc", None, height=70, second="#c27ba0")
        self.g_net.fmt = lambda v: human_size(v) + "/s"
        self.g_disk = Graph("Disk read / write", "", "#93c47d", None, height=70, second="#e06666")
        self.g_disk.fmt = lambda v: human_size(v) + "/s"
        for g in (self.g_cpu, self.g_temp, self.g_mem, self.g_net, self.g_disk):
            right.pack_start(g, False, False, 0)
        right.pack_start(section("Using the most CPU"), False, False, 0)
        self.proc_store = Gtk.ListStore(str, str, str, str, str)
        tv = Gtk.TreeView(model=self.proc_store)
        for i, (name, expand) in enumerate((("Program", True), ("CPU", False), ("Memory", False),
                                            ("Priority", False), ("PID", False))):
            r = Gtk.CellRendererText()
            if i:
                r.set_property("xalign", 1.0)
            else:
                r.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(name, r, text=i)
            col.set_expand(expand)
            tv.append_column(col)
        sw = Gtk.ScrolledWindow()
        sw.set_min_content_height(200)
        sw.add(tv)
        right.pack_start(sw, True, True, 0)
        outer.pack_start(right, True, True, 0)
        return outer

    def page_timeline(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(16)
        t = Gtk.Label(label="How long each part took", xalign=0)
        t.get_style_context().add_class("big")
        box.pack_start(t, False, False, 0)
        self.tl_note = Gtk.Label(xalign=0)
        self.tl_note.get_style_context().add_class("dim")
        self.tl_note.set_line_wrap(True)
        box.pack_start(self.tl_note, False, False, 0)
        self.timeline = Timeline()
        box.pack_start(self.timeline, False, False, 0)
        box.pack_start(section("Every part, against the last finished build"), False, False, 0)
        self.tl_store = Gtk.TreeStore(str, str, str, str)
        tv = Gtk.TreeView(model=self.tl_store)
        for i, (name, expand) in enumerate((("Part", True), ("Started", False), ("Took", False),
                                            ("Last build", False))):
            r = Gtk.CellRendererText()
            if i:
                r.set_property("xalign", 1.0)
            col = Gtk.TreeViewColumn(name, r, text=i)
            col.set_expand(expand)
            tv.append_column(col)
        self.tl_tree = tv
        box.pack_start(tv, False, False, 0)
        box.pack_start(section("Past builds"), False, False, 0)
        self.past_store = Gtk.ListStore(str, str, str, str)
        pv = Gtk.TreeView(model=self.past_store)
        for i, name in enumerate(("Started", "Kind", "Result", "Took")):
            col = Gtk.TreeViewColumn(name, Gtk.CellRendererText(), text=i)
            col.set_expand(i == 0)
            pv.append_column(col)
        box.pack_start(pv, False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.add(box)
        return scroll

    def page_isos(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(16)
        t = Gtk.Label(label="ISO files", xalign=0)
        t.get_style_context().add_class("big")
        box.pack_start(t, False, False, 0)
        p = Gtk.Label(label=ISO_OUT, xalign=0)
        p.get_style_context().add_class("dim")
        p.set_selectable(True)
        box.pack_start(p, False, False, 0)
        self.iso_store = Gtk.ListStore(str, str, str, str, str)    # name, size, made, checksum, path
        tv = Gtk.TreeView(model=self.iso_store)
        for i, (name, expand) in enumerate((("File", True), ("Size", False), ("Made", False),
                                            ("Checksum file", False))):
            col = Gtk.TreeViewColumn(name, Gtk.CellRendererText(), text=i)
            col.set_expand(expand)
            tv.append_column(col)
        self.iso_view = tv
        box.pack_start(tv, False, False, 0)
        bb = Gtk.Box(spacing=8)
        for label, cb in (("Open the folder", lambda *_: self.open_path(ISO_OUT)),
                          ("Check the checksum", self.verify_iso),
                          ("Copy the path", self.copy_iso_path),
                          ("Refresh", lambda *_: self.refresh_isos())):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            bb.pack_start(b, False, False, 0)
        b = Gtk.Button(label="Delete…")
        b.get_style_context().add_class("destructive-action")
        b.connect("clicked", self.delete_iso)
        bb.pack_end(b, False, False, 0)
        box.pack_start(bb, False, False, 0)
        self.iso_msg = Gtk.Label(xalign=0)
        self.iso_msg.set_use_markup(True)
        self.iso_msg.set_line_wrap(True)
        self.iso_msg.set_selectable(True)
        box.pack_start(self.iso_msg, False, False, 0)
        box.pack_start(section("Trying it in a virtual machine"), False, False, 0)
        help_ = Gtk.Label(xalign=0)
        help_.set_line_wrap(True)
        help_.set_markup(
            "VirtualBox does not work on this PC's current kernel (its module fails to build). "
            "Use <b>virt-manager</b> or <b>GNOME Boxes</b> instead; both use KVM, which is built into Linux.\n"
            "  1. Create a new virtual machine from the ISO file above.\n"
            "  2. Firmware: <b>UEFI</b>.  Memory: <b>4 GB or more</b>.  Disk: <b>40 GB or more</b>.\n"
            "  3. Start it, try SlateOS live, then run the installer.\n"
            "A test ISO has no Windows programs or gaming: those parts are empty stand-ins.")
        box.pack_start(help_, False, False, 0)
        self.refresh_isos()
        return box

    # ---------------------------------------------------------------- actions
    def shortcuts(self):
        acc = Gtk.AccelGroup()
        self.win.add_accel_group(acc)

        def key(accel, cb):
            k, mod = Gtk.accelerator_parse(accel)
            acc.connect(k, mod, 0, lambda *_: (cb(), True)[1])
        key("<Control>f", lambda: (self.stack.set_visible_child_name("log"), self.search.grab_focus()))
        key("<Control>m", self.toggle_mini)
        key("<Control>q", Gtk.main_quit)
        for i, name in enumerate(("overview", "log", "system", "timeline", "isos"), 1):
            key(f"<Control>{i}", lambda n=name: self.stack.set_visible_child_name(n))

    def show_shortcuts(self):
        self.message("Keyboard shortcuts",
                     "Ctrl+1 to Ctrl+5   the pages\nCtrl+F   search the log\n"
                     "Ctrl+M   the mini window\nCtrl+Q   quit (the build keeps running)")

    def about(self):
        d = Gtk.AboutDialog(transient_for=self.win, modal=True)
        d.set_program_name("SlateOS ISO build")
        d.set_comments("Watches and controls the SlateOS ISO build.\nClosing it never stops the build.")
        d.set_license_type(Gtk.License.GPL_3_0)
        if os.path.exists(ICON):
            try:
                d.set_logo(GdkPixbuf.Pixbuf.new_from_file_at_scale(ICON, 96, 96, True))
            except GLib.Error:
                pass
        d.run()
        d.destroy()

    def message(self, title, text, kind=Gtk.MessageType.INFO):
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=kind,
                              buttons=Gtk.ButtonsType.CLOSE, text=title)
        d.format_secondary_text(text)
        d.run()
        d.destroy()

    def confirm(self, title, text, ok="OK"):
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text=title)
        d.format_secondary_text(text)
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        b = d.add_button(ok, Gtk.ResponseType.OK)
        b.get_style_context().add_class("destructive-action")
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.OK

    @staticmethod
    def open_path(path):
        if path == ISO_OUT:
            os.makedirs(path, exist_ok=True)
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def start_build(self, mode):
        if build_running():
            self.message("A build is already running", "Wait for it to finish, or stop it first.")
            return
        if mode == "full":
            out = os.path.join(SRC, "wine", "out")
            wine = os.path.isdir(out) and any(f.startswith("slate-wine_") for f in os.listdir(out))
            if not wine and not self.confirm(
                    "Wine and Proton are not built",
                    "A full build needs slate-wine (wine/out) and slate-proton, which take many hours to "
                    "build on their own. Without them the full build stops near the end. Start it anyway?",
                    ok="Start anyway"):
                return
        if start(mode, self.win):
            self.last = {}
            self.saved_history_for = None
            self.stack.set_visible_child_name("overview")

    def on_pause(self, *_):
        paused = read(os.path.join(CTRL, "state")) == "paused"
        control_request("resume" if paused else "pause")
        self.guard_paused = False

    def on_gentle(self, w):
        control_request("nice-low" if w.get_active() else "nice-normal")

    def on_stop(self, *_):
        if self.confirm("Stop the build?",
                        "What the build keeps (the compiled KDE desktop) is reused next time; the "
                        "current step starts over. A stop in the middle of the ISO step can leave "
                        "folders mounted under /var/tmp/slate-build: restarting the PC clears them.",
                        ok="Stop the build"):
            control_request("stop")

    def toggle_mini(self):
        if self.mini:
            self.mini.destroy()
            self.mini = None
            return
        m = Gtk.Window(title="SlateOS build")
        m.set_decorated(False)
        m.set_keep_above(True)
        m.set_skip_taskbar_hint(True)
        m.set_default_size(340, 86)
        m.stick()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(10)
        top = Gtk.Box(spacing=8)
        self.mini_lab = Gtk.Label(xalign=0)
        self.mini_lab.set_use_markup(True)
        top.pack_start(self.mini_lab, True, True, 0)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.connect("clicked", lambda *_: self.toggle_mini())
        top.pack_end(close, False, False, 0)
        box.pack_start(top, False, False, 0)
        self.mini_bar = Gtk.ProgressBar()
        box.pack_start(self.mini_bar, False, False, 0)
        self.mini_sub = Gtk.Label(xalign=0)
        self.mini_sub.get_style_context().add_class("dim")
        box.pack_start(self.mini_sub, False, False, 0)
        ev = Gtk.EventBox()
        ev.add(box)

        def press(_w, e):
            if e.type == Gdk.EventType._2BUTTON_PRESS:
                self.win.show()
                self.win.present()
            elif e.button == 1:
                m.begin_move_drag(e.button, int(e.x_root), int(e.y_root), e.time)
        ev.connect("button-press-event", press)
        ev.set_tooltip_text("Drag to move · double-click for the full window")
        m.add(ev)
        m.show_all()
        self.mini = m
        self.tick()

    def on_close(self, *_):
        if self.cfg.get("mini_on_close") and build_running():
            self.win.hide()
            if not self.mini:
                self.toggle_mini()
            return True
        Gtk.main_quit()
        return False

    @staticmethod
    def copy_text(text):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)

    def failure_lines(self, n=40):
        lines = list(self.log.lines)
        hits = [i for i, l in enumerate(lines) if ERR.search(l) and not l.startswith("!! FAILED")]
        if not hits:
            return lines[-n:]
        last = hits[-1]
        return lines[max(0, last - n + 10):last + 12]

    def copy_report(self, *_):
        st = read_status() or {}
        report = ["SlateOS ISO build failure report",
                  f"When: {time.strftime('%Y-%m-%d %H:%M')}",
                  f"Kind: {st.get('MODE', '?')} build",
                  f"Step: {int(st.get('STAGE_INDEX', '0') or 0) + 1} of {st.get('NSTAGES', '?')}",
                  f"What failed: {st.get('DETAIL', '?')}",
                  "", "Lines around the error:", *self.failure_lines(),
                  "", "Last lines of the log:", *list(self.log.lines)[-40:]]
        self.copy_text("\n".join(report))
        notify("Failure report copied", "Paste it to Claude or into a bug report.", cfg=self.cfg)

    def jump_to_errors(self):
        self.stack.set_visible_child_name("log")
        self.filter.set_active_id("problems")

    def copy_log(self, *_):
        s, e = self.log_buf.get_bounds()
        self.copy_text(self.log_buf.get_text(s, e, False))

    # ---------------------------------------------------------------- ISO files
    def refresh_isos(self):
        self.iso_store.clear()
        files = []
        if os.path.isdir(ISO_OUT):
            files = sorted((f for f in os.listdir(ISO_OUT) if f.endswith(".iso")),
                           key=lambda f: os.path.getmtime(os.path.join(ISO_OUT, f)), reverse=True)
        for f in files:
            p = os.path.join(ISO_OUT, f)
            st = os.stat(p)
            self.iso_store.append([f, human_size(st.st_size),
                                   time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                                   "yes" if os.path.exists(p + ".sha256") else "no", p])
        self.iso_msg.set_text("" if files else "No ISO built yet. It appears here when the build finishes.")

    def selected_iso(self):
        model, it = self.iso_view.get_selection().get_selected()
        if it is None:
            it = model.get_iter_first()
        return model[it][4] if it else None

    def verify_iso(self, *_):
        p = self.selected_iso()
        if not p:
            return
        self.iso_msg.set_markup(f"Checking <b>{esc(os.path.basename(p))}</b>… (a minute or two for a big file)")

        def work():
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
                    h.update(chunk)
            got = h.hexdigest()
            want = (read(p + ".sha256").split() or [""])[0]
            if not want:
                msg = f"SHA-256: <tt>{got}</tt>\n(no .sha256 file to compare with)"
            elif got == want:
                msg = f"<span foreground='#3f9b5a'><b>The checksum matches.</b></span>  SHA-256 <tt>{got}</tt>"
            else:
                msg = (f"<span foreground='#d9534f'><b>The checksum does NOT match</b></span>: the file is "
                       f"damaged or incomplete.\nGot <tt>{got}</tt>\nExpected <tt>{want}</tt>")
            GLib.idle_add(self.iso_msg.set_markup, msg)
        threading.Thread(target=work, daemon=True).start()

    def copy_iso_path(self, *_):
        p = self.selected_iso()
        if p:
            self.copy_text(p)
            self.iso_msg.set_text(f"Copied: {p}")

    def delete_iso(self, *_):
        p = self.selected_iso()
        if p and self.confirm("Delete this ISO?", os.path.basename(p), ok="Delete"):
            for f in (p, p + ".sha256", p + ".sha256.asc"):
                try:
                    os.remove(f)
                except OSError:
                    pass
            self.refresh_isos()

    # ---------------------------------------------------------------- refresh
    def tick(self):
        for part in (self.tick_system, self.tick_build):
            try:
                part()
            except Exception as e:   # one bad reading must never stop the window
                import traceback
                traceback.print_exc()
                print(part.__name__, e, file=sys.stderr)
        return True

    def tick_system(self):
        sm = self.sys
        total, cores = sm.cpu()
        self.cpu_bar.set_value(total)
        self.cpu_val.set_text(f"{total:.0f}%")
        for (bar, val), pct in zip(self.core_rows, cores):
            bar.set_value(pct)
            val.set_text(f"{pct:.0f}%")
        avg, top = sm.freq()
        load = " ".join(read("/proc/loadavg").split()[:3])
        if avg:
            self.freq.set_text(f"Clock {avg:.2f} GHz on average, {top:.2f} GHz at most  ·  load {load}")
        up = float((read("/proc/uptime", "0").split() or ["0"])[0])
        self.uptime.set_text(f"Turned on {hms(up)} ago")

        pkg, ctemps = sm.temps()
        self.cur_temp = pkg
        if pkg is not None:
            self.peak = max(self.peak, pkg)
            note = ""
            if pkg >= 98:
                note = " — very hot: the processor slows itself down to cool off"
            elif pkg >= 85:
                note = " — hot, which is normal for hours of compiling"
            self.temp_lab.set_markup(
                f"<span size='xx-large' weight='bold' foreground='{temp_colour(pkg)}'>{pkg:.0f} °C</span>"
                f"  <span alpha='70%'>processor{note}</span>")
            self.temp_peak.set_text(f"Hottest since this window opened: {self.peak:.0f} °C")
        for i, (k, v) in enumerate(ctemps.items()):
            cell = self.temp_cells.get(k)
            if cell is None:
                cell = Gtk.Label(xalign=0)
                cell.set_use_markup(True)
                self.temp_grid.attach(cell, i % 4, i // 4, 1, 1)
                cell.show()
                self.temp_cells[k] = cell
            cell.set_markup(f"<span alpha='70%'>{esc(k)}</span> "
                            f"<span foreground='{temp_colour(v)}'><b>{v:.0f}°</b></span>")

        mem = sm.memory()
        gb = 1024 ** 3
        used = mem.get("MemTotal", 0) - mem.get("MemAvailable", 0)
        ram_pct = 100 * used / mem["MemTotal"] if mem.get("MemTotal") else 0
        self.ram_bar.set_value(ram_pct)
        self.ram_val.set_text(f"{used / gb:.1f} / {mem.get('MemTotal', 0) / gb:.1f} GB")
        sw_t = mem.get("SwapTotal", 0)
        sw_u = sw_t - mem.get("SwapFree", 0)
        self.swap_bar.set_value(100 * sw_u / sw_t if sw_t else 0)
        self.swap_val.set_text(f"{sw_u / gb:.1f} / {sw_t / gb:.1f} GB")
        d = os.statvfs("/")
        tot, free = d.f_blocks * d.f_frsize, d.f_bavail * d.f_frsize
        self.disk_bar.set_value(100 * (tot - free) / tot if tot else 0)
        self.disk_val.set_text(f"{free / 1e9:.0f} GB free of {tot / 1e9:.0f}")

        bat = sm.battery()
        self.bat = bat
        if bat:
            self.bat_bar.set_value(bat["cap"])
            w = f", {bat['watts']:.1f} W" if bat.get("watts") and bat["status"] == "Discharging" else ""
            self.bat_val.set_text(f"{bat['cap']}% {bat['status'].lower()}{w}")
            if bat["status"] == "Discharging":
                self.bat_note.set_markup("<span foreground='#e69138'><b>Not plugged in.</b> A build drains "
                                         "the battery fast, and stops if the PC turns off.</span>")
            else:
                self.bat_note.set_text("")
        down, upl, rd, wr = sm.rates()
        self.io_lab.set_text(f"Network ↓ {human_size(down)}/s  ↑ {human_size(upl)}/s   ·   "
                             f"Disk read {human_size(rd)}/s, write {human_size(wr)}/s")

        self.g_cpu.push(total)
        self.g_cpu_small.push(total)
        if pkg is not None:
            self.g_temp.push(pkg)
            self.g_temp_small.push(pkg)
        self.g_mem.push(used / gb, sw_u / gb)
        self.g_ram_small.push(ram_pct)
        self.g_net.push(down, upl)
        self.g_disk.push(rd, wr)

        rows = sm.processes()
        if self.stack.get_visible_child_name() == "system":
            self.proc_store.clear()
            for pct, name, rss, nice, pid in rows:
                prio = "low" if nice > 0 else ("high" if nice < 0 else "normal")
                self.proc_store.append([name, f"{pct:.0f}%", human_size(rss), prio, pid])

    def expected(self, kind, name, default):
        """How long this part took in the last finished build, else default (seconds)."""
        for h in reversed(self.history):
            if h.get("result") == "done":
                v = h.get(kind, {}).get(name)
                if v:
                    return v
        return default

    def tick_build(self):
        lg = self.log
        lg.poll()
        st = read_status()
        now = time.time()
        events = read_events()
        running = build_running()
        ctl = running and control_alive()
        ctl_state = read(os.path.join(CTRL, "state")) if ctl else ""
        self.start_btn.set_sensitive(not running)
        for b in (self.pause_btn, self.gentle_btn, self.stop_btn):
            b.set_sensitive(ctl)
        tip = None if ctl else ("No build is running." if not running else
                                "Available from the next build: this one started before the controls existed.")
        self.pause_btn.set_tooltip_text(tip or "Pause the build; Resume carries on where it was")
        self.gentle_btn.set_tooltip_text(tip or "Lower the build's priority so the PC stays responsive "
                                                "(the build gets slower)")
        self.stop_btn.set_tooltip_text(tip or "Stop the build")
        self.pause_btn.set_label("Resume" if ctl_state == "paused" else "Pause")
        prio = ctl and read(os.path.join(CTRL, "priority")) == "low"
        if self.gentle_btn.get_active() != prio:
            self.gentle_btn.handler_block(self.gentle_handler)
            self.gentle_btn.set_active(prio)
            self.gentle_btn.handler_unblock(self.gentle_handler)

        if st is None:
            self.ov_title.set_text("No build yet")
            self.now.set_markup("Use <b>Start build</b> in the top-left corner.")
            self.render_log()
            return

        n = int(st.get("NSTAGES", "0") or 0)
        stages = []
        for i in range(n):
            parts = (st.get(f"STAGE_{i}", "") + "||").split("|")
            stages.append((parts[1] or f"Step {i + 1}", int(parts[2]) if parts[2].isdigit() else 1))
        if not stages:
            return
        idx = min(int(st.get("STAGE_INDEX", "0") or 0), n - 1)
        state = st.get("STAGE_STATE", "running")
        raw_detail = st.get("DETAIL", "")
        started = int(st.get("STARTED", now) or now)
        stage_start = int(st.get("STAGE_START", now) or now)
        mode = st.get("MODE", "test")
        if state == "running" and not running:
            state = "stopped"
        if state == "running" and ctl_state == "paused":
            state = "paused"

        # when each part started: from events when the build writes them, else
        # the first time this app saw it (kept across restarts of the app)
        key = str(started)
        seen = self.seen.setdefault(key, {"stage": {}, "package": {}, "step": {}, "desktop": {}})
        stage_t, desk_t, pkg_t, step_t = {}, {}, {}, {}
        end_t = None
        for t, kind, text in events:
            if t < started - 5:
                continue
            if kind == "stage" and text.split()[0].isdigit():
                stage_t.setdefault(int(text.split()[0]) - 1, t)
            elif kind == "desktop" and text.split():
                desk_t.setdefault(text.split()[-1], t)
            elif kind == "package":
                pkg_t.setdefault(text, t)
            elif kind == "step":
                for name, _ in ISO_STEPS:
                    if name in text:
                        step_t.setdefault(name, t)
            elif kind in ("done", "failed"):
                end_t = t
        stage_t.setdefault(idx, stage_start)
        seen["stage"].setdefault(str(idx), stage_start)
        m = re.search(r"component (\d+)/\d+: (\S+)", raw_detail)
        if m:
            seen["desktop"].setdefault(m.group(2), int(now))
        for app in lg.apps:
            seen["package"].setdefault(app, int(now))
        if lg.iso_step >= 0:
            seen["step"].setdefault(ISO_STEPS[lg.iso_step][0], int(now))
        for k, v in seen["stage"].items():
            stage_t.setdefault(int(k), v)
        for src_, dst in ((seen["desktop"], desk_t), (seen["package"], pkg_t), (seen["step"], step_t)):
            for k, v in src_.items():
                dst.setdefault(k, v)
        if now - self.times.get("seen", 0) > 20:
            for k in [k for k in self.seen if k != key][:-4]:
                del self.seen[k]
            save_json(SEEN, self.seen)
            self.times["seen"] = now
        if state == "done" and not end_t:
            end_t = int(st.get("UPDATED", now) or now)

        # progress inside the step, 0..100
        elapsed_stage = now - stage_start
        frac, sub_text, eta = 0.0, "", None
        detail = esc(raw_detail)
        if state == "done":
            frac = 100.0
        elif idx == 4 and m:
            k = int(m.group(1))
            frac = sum(DESKTOP_SHARE[:k - 1]) + DESKTOP_SHARE[min(k, 4) - 1] * lg.desk_pct / 100
            detail = f"Compiling <b>{esc(m.group(2))}</b>, KDE part {k} of 4"
            sub_text = f"This part is compiled to {lg.desk_pct}%"
        elif idx == 5:
            frac = float(sum(s for _, s in ISO_STEPS[:max(lg.iso_step, 0)]))
            if lg.iso_step <= 1 and lg.apps and lg.fetching:
                k = len(lg.apps)
                frac = ISO_STEPS[0][1] * (k * 100) / (N_APPS * 100)
                detail = (f"<b>{esc(lg.apps[-1])}</b> is done. Downloading the tools the next app needs "
                          f"({esc(lg.fetching)}); this part is internet speed, not the processor")
                sub_text = f"{k} of {N_APPS} SlateOS apps done"
            elif lg.iso_step <= 1 and lg.apps:
                k = len(lg.apps)
                frac = ISO_STEPS[0][1] * ((k - 1) * 100 + lg.app_pct) / (N_APPS * 100)
                detail = f"Building <b>{esc(lg.apps[-1])}</b>, SlateOS app {k} of {N_APPS}"
                sub_text = f"This app is compiled to {lg.app_pct}%"
                times = sorted(pkg_t[a] for a in lg.apps if a in pkg_t)
                spans = [b - a for a, b in zip(times, times[1:])]
                if not events:          # the first app this window saw may have been half done
                    spans = spans[1:]
                each = sum(spans) / len(spans) if spans else 900
                eta = each * (N_APPS - k) + each * (100 - lg.app_pct) / 100 \
                    + self.expected("rest", "iso", ISO_REST_MIN * 60)
            elif lg.iso_step >= 2:
                detail = f"Putting the ISO together: <b>{esc(lg.iso_step_text)}</b>"
                sub_text = f"ISO step {lg.iso_step - 1} of {len(ISO_STEPS) - 2}"
        else:
            exp = self.expected("stage", str(idx), stages[idx][1] * 60)
            frac = min(95.0, elapsed_stage * 100 / max(1, exp))
        if not raw_detail and idx not in (4, 5):
            detail = esc(stages[idx][0])

        total = sum(mm for _, mm in stages) or 1
        done_min = sum(mm for _, mm in stages[:idx])
        pct = 100.0 if state == "done" else (done_min * 100 + stages[idx][1] * frac) / total
        if eta is None and state in ("running", "paused") and frac >= 3 and elapsed_stage >= 120:
            eta = elapsed_stage * (100 - frac) / frac
        if eta is not None:
            eta += sum(self.expected("stage", str(i), stages[i][1] * 60) for i in range(idx + 1, n))

        # header, bar, estimate
        self.ov_title.set_text(f"SlateOS {mode} build")
        label, cls = {"done": ("FINISHED", "ok"), "failed": ("FAILED", "bad"), "stopped": ("STOPPED", "bad"),
                      "paused": ("PAUSED", "pause")}.get(state, ("RUNNING", "run"))
        ctx = self.pill.get_style_context()
        for c in ("ok", "bad", "run", "idle", "pause"):
            ctx.remove_class(c)
        ctx.add_class(cls)
        self.pill.set_text(label)
        self.bar.set_fraction(max(0.0, min(1.0, pct / 100)))
        self.pct.set_text(f"{int(pct)}%")
        active = state in ("running", "paused")
        self.win.set_title(f"{int(pct)}% · Slate Console" if active else f"{label.title()} · Slate Console")
        self.hb.set_subtitle(f"{label.title()}  ·  {int(pct)}%  ·  step {idx + 1} of {n}")
        if state == "done":
            txt = f"Took <b>{hms(end_t - started)}</b>  ({clock(started)} to {clock(end_t)})"
        else:
            txt = f"Running for <b>{hms(now - started)}</b>  (started {clock(started)})"
            if eta is not None and active:
                txt += f"      About <b>{hms(eta)}</b> left, done around <b>{clock(now + eta)}</b>  (rough)"
        if state == "paused":
            txt += "      <span foreground='#6fa8dc'><b>Paused</b></span>"
        self.eta.set_markup(txt)
        self.launcher(pct / 100, active, state == "failed")

        # the steps, with how long each took
        if len(self.step_widgets) != n:
            for c in self.steps_grid.get_children():
                self.steps_grid.remove(c)
            self.step_widgets = []
            for i in range(n):
                a, b, c = Gtk.Label(xalign=0), Gtk.Label(xalign=0), Gtk.Label(xalign=1)
                for w in (a, b):
                    w.set_use_markup(True)
                c.get_style_context().add_class("dim")
                self.steps_grid.attach(a, 0, i, 1, 1)
                self.steps_grid.attach(b, 1, i, 1, 1)
                self.steps_grid.attach(c, 2, i, 1, 1)
                self.step_widgets.append((a, b, c))
            self.steps_grid.show_all()
        for i, (title, mins) in enumerate(stages):
            a, b, c = self.step_widgets[i]
            t = esc(title)
            took = ""
            if i < idx or state == "done":
                a.set_markup("<span foreground='#3f9b5a'>✔</span>")
                b.set_markup(t)
                if i in stage_t and (i + 1) in stage_t:
                    took = hms(stage_t[i + 1] - stage_t[i])
                elif i == idx and end_t and i in stage_t:
                    took = hms(end_t - stage_t[i])
            elif i == idx and state in ("failed", "stopped"):
                a.set_markup("<span foreground='#d9534f'>✘</span>")
                b.set_markup(f"<b>{t}</b>")
            elif i == idx:
                a.set_markup("⏸" if state == "paused" else "<span foreground='#c99a2e'>▶</span>")
                b.set_markup(f"<b>{t}</b>")
                took = f"{hms(elapsed_stage)} so far"
            else:
                a.set_markup("<span alpha='40%'>·</span>")
                b.set_markup(f"<span alpha='55%'>{t}</span>")
                took = f"about {hms(self.expected('stage', str(i), mins * 60))}"
            c.set_text(took)

        if active:
            self.now.set_markup(f"<b>Now:</b> {detail}")
        else:
            self.now.set_markup({"done": "<b>The ISO is ready.</b>",
                                 "failed": "<b>The build stopped with an error.</b>  See below.",
                                 "stopped": "<b>The build is not running</b>: it was stopped, or the PC restarted."
                                 }.get(state, ""))
        self.sub_bar.set_fraction(max(0.0, min(1.0, frac / 100)))
        self.sub_lab.set_text(sub_text or f"This step: {int(frac)}%")
        bits = [f"Log: {lg.count:,} lines"]
        if self.cur_temp is not None:
            bits.append(f"Processor <span foreground='{temp_colour(self.cur_temp)}'><b>{self.cur_temp:.0f} °C</b></span>")
        if prio:
            bits.append("<b>Gentle mode</b> on")
        if self.bat and self.bat["status"] == "Discharging":
            bits.append("<span foreground='#e69138'><b>On battery</b></span>")
        if not ctl and running:
            bits.append("<span alpha='70%'>Pause, Gentle mode and Stop work from the next build</span>")
        self.quick.set_markup("   ·   ".join(bits))

        if state == "failed":
            self.fail_title.set_markup(f"<b>What failed:</b> {esc(raw_detail)}\nThe lines around the error are "
                                       "below. Copy the report and paste it to Claude to get it fixed.")
            buf = self.fail_view.get_buffer()
            want = "\n".join(self.failure_lines())
            if buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) != want:
                buf.set_text(want)
            self.fail_card.show()
        else:
            self.fail_card.hide()
        if state == "done":
            size = human_size(os.path.getsize(raw_detail)) if raw_detail and os.path.exists(raw_detail) else ""
            self.done_title.set_markup(f"<b>The ISO is ready</b>   {size}\n<tt>{esc(raw_detail)}</tt>")
            self.done_card.show()
            if self.times.get("isos") != started:
                self.refresh_isos()
                self.times["isos"] = started
        else:
            self.done_card.hide()

        self.render_log()
        self.update_timeline(stages, stage_t, desk_t, pkg_t, step_t, idx, state, now, end_t, bool(events))
        self.notifications(state, idx, stages, pct, st)
        self.thermal_guard(state, ctl)
        self.save_history(state, started, mode, stage_t, desk_t, pkg_t, step_t, end_t, n)
        self.build_disk_usage()

        if self.mini:
            self.mini_lab.set_markup(f"<b>SlateOS build</b>   {int(pct)}%   <span alpha='70%'>{label.lower()}</span>")
            self.mini_bar.set_fraction(max(0.0, min(1.0, pct / 100)))
            bits = []
            if eta and active:
                bits.append(f"{hms(eta)} left")
            if self.cur_temp is not None:
                bits.append(f"{self.cur_temp:.0f} °C")
            bits.append(f"step {idx + 1} of {n}")
            self.mini_sub.set_text("   ·   ".join(bits))

    def build_disk_usage(self):
        now = time.time()
        if now - self.times.get("du", 0) < 120:
            return
        self.times["du"] = now

        def work():
            try:
                out = subprocess.run(["du", "-sx", "--block-size=1", WORK], capture_output=True,
                                     text=True, timeout=90).stdout.split()
                size = int(out[0]) if out else 0
            except (subprocess.SubprocessError, ValueError, OSError):
                return
            GLib.idle_add(self.build_disk.set_text,
                          f"Build files in {WORK}: at least {human_size(size)} (the part this app may read)")
        threading.Thread(target=work, daemon=True).start()

    def launcher(self, progress, visible, urgent):
        """Progress on the taskbar entry (the launcher API KDE's taskbar reads)."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            props = {"progress": GLib.Variant("d", float(progress)),
                     "progress-visible": GLib.Variant("b", bool(visible)),
                     "urgent": GLib.Variant("b", bool(urgent))}
            bus.emit_signal(None, "/com/slateos/isobuild", "com.canonical.Unity.LauncherEntry", "Update",
                            GLib.Variant("(sa{sv})", (f"application://{APP_ID}.desktop", props)))
        except GLib.Error:
            pass

    def render_log(self, force=False):
        lg = self.log
        mode = self.filter.get_active_id() or "all"
        q = self.search.get_text().strip().lower()
        key = (lg.generation, mode, q)

        def keep(line):
            if q and q not in line.lower():
                return False
            if mode == "errors":
                return bool(ERR.search(line))
            if mode == "problems":
                return bool(ERR.search(line) or WARN.search(line))
            if mode == "milestones":
                return line.startswith(MILESTONE) or "dpkg-buildpackage: info: source package" in line
            return True

        def tag_for(line):
            if line.startswith("[control]"):
                return "ctl"
            if line.startswith(MILESTONE) or "dpkg-buildpackage: info: source package" in line:
                return "error" if line.startswith("!! ") else "mile"
            if ERR.search(line):
                return "error"
            if WARN.search(line):
                return "warn"
            return None

        def put(lines):
            for line in lines:
                end = self.log_buf.get_end_iter()
                line_start = self.log_buf.create_mark(None, end, True)
                tag = tag_for(line)
                if tag:
                    self.log_buf.insert_with_tags_by_name(end, line + "\n", tag)
                else:
                    self.log_buf.insert(end, line + "\n")
                if q:
                    low = line.lower()
                    pos = low.find(q)
                    while pos >= 0:
                        a = self.log_buf.get_iter_at_mark(line_start)
                        a.forward_chars(pos)
                        b = a.copy()
                        b.forward_chars(len(q))
                        self.log_buf.apply_tag_by_name("hit", a, b)
                        pos = low.find(q, pos + 1)
                self.log_buf.delete_mark(line_start)

        if force or key != self.rendered_key:
            self.log_buf.set_text("")
            put([l for l in lg.lines if keep(l)][-4000:])
            self.rendered_key = key
        elif lg.new:
            put([l for l in lg.new if keep(l)])
            extra = self.log_buf.get_line_count() - 5000
            if extra > 0:
                self.log_buf.delete(self.log_buf.get_start_iter(), self.log_buf.get_iter_at_line(extra))
        else:
            return
        self.log_info.set_text(f"{lg.count:,} lines in the log  ·  {lg.errors:,} contain an error word "
                               f"(most are harmless)  ·  {lg.warnings:,} warnings  ·  "
                               "the newest 5,000 matching lines are shown")
        if self.follow.get_active():
            adj = self.log_sw.get_vadjustment()
            GLib.idle_add(lambda: adj.set_value(adj.get_upper()) or False)

    def update_timeline(self, stages, stage_t, desk_t, pkg_t, step_t, idx, state, now, end_t, has_events):
        if self.stack.get_visible_child_name() != "timeline" and now - self.times.get("tl", 0) < 30:
            return
        self.times["tl"] = now
        colours = ["#8e9aaf", "#a3b18a", "#d4a373", "#9d8189", "#7d8fb3", "#666B77"]
        finished = state in ("done", "failed", "stopped")
        rows = []
        for i, (title, _) in enumerate(stages):
            if i in stage_t:
                e = stage_t.get(i + 1)
                if e is None and i == idx and finished:
                    e = end_t or now
                rows.append((f"{i + 1}. {title}", stage_t[i], e, colours[i % len(colours)]))
        self.timeline.set_rows(rows)
        self.tl_note.set_text(
            "Times come from the build itself." if has_events else
            "This build started before the build recorded its own times: a part shows the moment this "
            "app first saw it, and parts it never saw show no time. The next build records everything.")

        def last(kind, name):
            for h in reversed(self.history):
                if h.get("result") == "done" and h.get(kind, {}).get(name):
                    return hms(h[kind][name])
            return ""

        def took(s, e):
            if not s:
                return ""
            if e and not has_events and e - s < 3:
                return "before this app"     # already over when the app first looked
            return hms(e - s) if e else "running"

        self.tl_store.clear()
        for i, (title, _) in enumerate(stages):
            s = stage_t.get(i)
            e = stage_t.get(i + 1) or (end_t if finished and i == idx else None)
            parent = self.tl_store.append(None, [f"{i + 1}. {title}", clock(s) if s else "", took(s, e),
                                                 last("stage", str(i))])
            if i == 4:
                order = [p for p in DESKTOP_PARTS if p in desk_t]
                for j, p in enumerate(order):
                    nxt = desk_t.get(order[j + 1]) if j + 1 < len(order) else stage_t.get(5)
                    self.tl_store.append(parent, [p, clock(desk_t[p]), took(desk_t[p], nxt), last("desktop", p)])
            if i == 5:
                apps = sorted(pkg_t, key=pkg_t.get)
                later_steps = sorted(t for nm, t in step_t.items() if nm not in (ISO_STEPS[0][0], ISO_STEPS[1][0]))
                for j, a in enumerate(apps):
                    nxt = pkg_t[apps[j + 1]] if j + 1 < len(apps) else (later_steps[0] if later_steps else None)
                    self.tl_store.append(parent, [f"app  {a}", clock(pkg_t[a]), took(pkg_t[a], nxt),
                                                  last("package", a)])
                steps = sorted((nm for nm in step_t if nm not in (ISO_STEPS[0][0], ISO_STEPS[1][0])),
                               key=step_t.get)
                for j, nm in enumerate(steps):
                    nxt = step_t[steps[j + 1]] if j + 1 < len(steps) else (end_t if finished else None)
                    self.tl_store.append(parent, [f"ISO  {nm.strip()}", clock(step_t[nm]), took(step_t[nm], nxt),
                                                  last("step", nm)])
        self.tl_tree.expand_all()

        self.past_store.clear()
        for h in reversed(self.history[-15:]):
            self.past_store.append([time.strftime("%Y-%m-%d %H:%M", time.localtime(h.get("started", 0))),
                                    h.get("mode", ""), h.get("result", ""), hms(h.get("took", 0))])

    def save_history(self, state, started, mode, stage_t, desk_t, pkg_t, step_t, end_t, n):
        if state not in ("done", "failed") or self.saved_history_for == started:
            return
        self.saved_history_for = started
        if any(h.get("started") == started for h in self.history):
            return
        end = end_t or time.time()

        def spans(d, last_end):
            ks = sorted(d, key=d.get)
            out = {}
            for j, k in enumerate(ks):
                e = d[ks[j + 1]] if j + 1 < len(ks) else last_end
                if e:
                    out[k] = int(e - d[k])
            return out
        later = sorted(t for nm, t in step_t.items() if nm not in (ISO_STEPS[0][0], ISO_STEPS[1][0]))
        rec = {"started": started, "mode": mode, "result": state, "took": int(end - started),
               "stage": {str(i): int((stage_t.get(i + 1) or end) - t) for i, t in stage_t.items() if i < n},
               "desktop": spans(desk_t, stage_t.get(5)),
               "package": spans(pkg_t, later[0] if later else None),
               "step": spans({k: v for k, v in step_t.items() if k not in (ISO_STEPS[0][0], ISO_STEPS[1][0])}, end)}
        if later:
            rec["rest"] = {"iso": int(end - later[0])}
        self.history.append(rec)
        self.history = self.history[-30:]
        save_json(HISTORY, self.history)

    def notifications(self, state, idx, stages, pct, st):
        cfg = self.cfg
        key = st.get("STARTED")
        if self.last.get("key") != key:
            # the first look at this build: note where it is, announce nothing old
            self.last = {"key": key, "stage": idx, "state": state, "hot": 0, "bat": False}
            return
        if idx != self.last["stage"] and state in ("running", "paused"):
            prev = stages[self.last["stage"]][0] if self.last["stage"] < len(stages) else ""
            notify(f"SlateOS build: step {idx + 1} of {len(stages)}",
                   f"Done: {prev}\nNow: {stages[idx][0]}   ({int(pct)}%)", cfg=cfg, sound="message")
        self.last["stage"] = idx
        if state != self.last["state"]:
            if state == "done":
                notify("The SlateOS ISO is ready", st.get("DETAIL", ""), cfg=cfg, sound="complete")
            elif state == "failed":
                notify("The SlateOS build failed", st.get("DETAIL", "") + "\nOpen the app to see why.",
                       urgency="critical", cfg=cfg, sound="dialog-error")
            elif state == "stopped":
                notify("The SlateOS build stopped", "It is no longer running.", urgency="critical",
                       cfg=cfg, sound="dialog-warning")
            elif state == "paused":
                notify("SlateOS build paused", "Resume it from the app.", cfg=cfg)
            elif state == "running" and self.last["state"] == "paused":
                notify("SlateOS build resumed", "", cfg=cfg)
            self.last["state"] = state
        t = self.cur_temp
        if t is not None and t >= 97 and time.time() - self.last.get("hot", 0) > 900:
            notify("The processor is very hot", f"{t:.0f} °C. Make sure the vents are not blocked.",
                   urgency="critical", cfg=cfg, sound="dialog-warning")
            self.last["hot"] = time.time()
        bat = self.bat
        if bat and bat["status"] == "Discharging" and state == "running":
            if not self.last.get("bat"):
                notify("The PC is on battery", "Plug the charger in: the build stops if the PC turns off.",
                       urgency="critical", cfg=cfg, sound="dialog-warning")
                self.last["bat"] = True
        elif bat:
            self.last["bat"] = False

    def thermal_guard(self, state, ctl):
        t = self.cur_temp
        if not (self.cfg.get("guard") and ctl and t is not None):
            self.hot_since = self.cool_since = None
            return
        now = time.time()
        if state == "running" and t >= self.cfg["guard_hot"]:
            self.hot_since = self.hot_since or now
            if now - self.hot_since >= 20:
                control_request("pause")
                self.guard_paused = True
                self.hot_since = None
                notify("Build paused to cool down", f"The processor reached {t:.0f} °C. The build resumes "
                       f"by itself at {self.cfg['guard_cool']} °C.", urgency="critical", cfg=self.cfg,
                       sound="dialog-warning")
        else:
            self.hot_since = None
        if state == "paused" and self.guard_paused and t <= self.cfg["guard_cool"]:
            self.cool_since = self.cool_since or now
            if now - self.cool_since >= 20:
                control_request("resume")
                self.guard_paused = False
                self.cool_since = None
                notify("Build resumed", f"The processor cooled to {t:.0f} °C.", cfg=self.cfg)
        else:
            self.cool_since = None


def start(mode, parent=None):
    """Ask for the password with the system dialog and start the build, detached."""
    script = os.path.join(TOOLS, "build-iso-root.sh")
    r = subprocess.run(["pkexec", "/bin/sh", "-c",
                        f'setsid nohup "{script}" "{mode}" >/dev/null 2>&1 < /dev/null &'])
    if r.returncode != 0:
        d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.ERROR,
                              buttons=Gtk.ButtonsType.CLOSE, text="The build was not started")
        d.format_secondary_text("The administrator password was not given.")
        d.run()
        d.destroy()
        return False
    time.sleep(2)
    return True


def main():
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Slate Console")
    args = sys.argv[1:]
    if args[:1] == ["--start"]:
        if not start(args[1] if len(args) > 1 else "test"):
            return 1
    app = App()
    if "--page" in args and args.index("--page") + 1 < len(args):
        app.stack.set_visible_child_name(args[args.index("--page") + 1])
        app.tick()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())

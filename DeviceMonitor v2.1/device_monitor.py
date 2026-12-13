"""DEVICE MONITOR – Hardware Intelligence
Programa de escritorio para Windows (Python 3.13). Solo requiere: pip install psutil
Solo muestra datos reales leídos del sistema; lo que no se puede leer aparece como N/D.
Capas: 1) lectura de datos (sin interfaz)  2) interfaz tkinter con estilo macOS (cristal, tarjetas redondeadas, barra lateral).
"""
import ctypes, json, math, os, platform, re, subprocess, sys, threading, time, urllib.request
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
import psutil

APP = "DEVICE MONITOR – Hardware Intelligence"
VERSION = "2.1"
HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
CFG = HOME / "settings.json"
NA = "No disponible en este equipo"
DARK = dict(bg="#1c1c1e", side="#232326", top="#2a2a2d", card="#2c2c2e", line="#3d3d41", tx="#f5f5f7", mut="#9a9aa1",
            ac="#0a84ff", ac2="#64d2ff", seg="#636366", ok="#30d158", est="#ffd60a", shd=1.0, sheen=.12)
LIGHT = dict(bg="#f2f2f7", side="#e8e8ee", top="#f8f8fb", card="#ffffff", line="#dcdce2", tx="#1d1d1f", mut="#6e6e73",
             ac="#007aff", ac2="#32ade6", seg="#ffffff", ok="#34c759", est="#b25f00", shd=.45, sheen=.0)
WARN, BAD = "#ffd60a", "#ff453a"
TAGS = {"r": "REAL", "e": "ESTIMADO", "w": ""}
S = dict(theme="Oscuro", every=2, anim=True, alerts=True, glass=True)
try:
    S.update(json.loads(CFG.read_text(encoding="utf-8")))
except Exception:
    pass
P = dict(DARK if S["theme"] == "Oscuro" else LIGHT)

# ───────────────────────── 1) CAPA DE DATOS ─────────────────────────
NOWIN = 0x08000000 if os.name == "nt" else 0
STATIC_PS = ("$o=@{};$o.cpu=Get-CimInstance Win32_Processor|select Name,Manufacturer,MaxClockSpeed,NumberOfCores,NumberOfEnabledCore,NumberOfLogicalProcessors;"
             "$o.mem=Get-CimInstance Win32_PhysicalMemory|select SMBIOSMemoryType,Speed,ConfiguredClockSpeed,Manufacturer,DeviceLocator,Capacity;"
             "$o.gpu=Get-CimInstance Win32_VideoController|select Name;"
             "$o.disk=Get-PhysicalDisk|select FriendlyName,MediaType,BusType;"
             "$o.sys=Get-CimInstance Win32_ComputerSystem|select Manufacturer,Model;"
             "$o.os=Get-CimInstance Win32_OperatingSystem|select Caption,Version,OSArchitecture;"
             "$o|ConvertTo-Json -Depth 4 -Compress")
BAT_PS = ("$o=@{};"
          "try{$o.full=(Get-CimInstance -Namespace root/wmi BatteryFullChargedCapacity -EA Stop).FullChargedCapacity}catch{};"
          "try{$o.design=(Get-CimInstance -Namespace root/wmi BatteryStaticData -EA Stop).DesignedCapacity}catch{};"
          "try{$o.cycles=(Get-CimInstance -Namespace root/wmi BatteryCycleCount -EA Stop).CycleCount}catch{};"
          "try{$o.volt=(Get-CimInstance -Namespace root/wmi BatteryStatus -EA Stop).Voltage}catch{};"
          "$o|ConvertTo-Json -Compress")
PARK_PS = ("Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -EA Stop"
           "|Where-Object { $_.Name -notmatch '_Total' }|select Name,ParkingStatus|ConvertTo-Json -Compress")
# Códigos de fabricante JEDEC que Windows muestra tal cual cuando el módulo no trae el nombre en texto
JEDEC = {"80CE": "Samsung", "80AD": "SK Hynix", "802C": "Micron", "859B": "Crucial", "04CD": "G.Skill",
         "029E": "Corsair", "9801": "Kingston", "0198": "Kingston"}
NO_MAKER = {"", "unknown", "undefined", "default string", "not specified", "n/a", "none", "oem", "invalid", "to be filled by o.e.m."}
MEMTYPE = {24: "DDR3", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3", 30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}


def ps(script, timeout=25):
    if os.name != "nt":
        return None
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)
        return json.loads(r.stdout) if r.stdout.strip() else None
    except Exception:
        return None


def aslist(x):
    return x if isinstance(x, list) else ([x] if x else [])


def first(x):
    return (aslist(x) or [{}])[0]


def wifi_info():
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True,
                             timeout=8, creationflags=NOWIN, errors="replace").stdout
    except Exception:
        return None
    d = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            d.setdefault(k.strip().lower(), v.strip())
    return d or None


def pick(d, *subs):
    for k, v in (d or {}).items():
        if not k.startswith("bssid") and any(s in k for s in subs) and v:
            return v


def active_adapter(wifi_up):
    stats = psutil.net_if_stats()
    best = None
    for name, addrs in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup or "loopback" in name.lower():
            continue
        ip = next((a.address for a in addrs if a.family.name == "AF_INET" and not a.address.startswith("127.")), None)
        mac = next((a.address for a in addrs if a.family == psutil.AF_LINK), None)
        if not ip:
            continue
        isw = any(w in name.lower() for w in ("wi-fi", "wifi", "wlan", "wireless", "inal"))
        if best is None or (wifi_up and isw):
            best = (name, ip, mac)
    return best


def ram_maker(raw):
    """Nombre del fabricante de un módulo RAM, o 'Desconocido' si el sistema no lo informa."""
    t = str(raw or "").strip()
    if t.lower() in NO_MAKER or set(t) <= set("0Ff"):
        return "Desconocido"
    if re.fullmatch(r"[0-9A-Fa-f]{4}", t):
        return JEDEC.get(t.upper(), "Desconocido")
    return t


def ram_makers(st):
    """Una línea por módulo instalado (Win32_PhysicalMemory). None si la consulta no devolvió módulos."""
    mods = aslist(st.get("mem"))
    if not mods:
        return None
    lines = []
    for i, m in enumerate(mods, 1):
        cap = m.get("Capacity")
        line = ram_maker(m.get("Manufacturer")) + (f" ({int(cap) / 2 ** 30:g} GB)" if cap else "")
        lines.append(f"{m.get('DeviceLocator') or 'Módulo ' + str(i)}: {line}" if len(mods) > 1 else line)
    return "\n".join(lines)


def core_info(st, ex, busy):
    """(texto, tipo) con núcleos físicos y procesadores lógicos (hilos) activos; None si no se puede leer.
    Físicos habilitados: Win32_Processor. Lógicos activos: psutil/Windows. Aparcados: contadores de Windows."""
    cps = aslist(st.get("cpu"))
    phys = psutil.cpu_count(logical=False) or sum(c.get("NumberOfCores") or 0 for c in cps) or None
    log = psutil.cpu_count()
    if not log:
        return None
    enabled = sum(c.get("NumberOfEnabledCore") or 0 for c in cps) or phys
    items = aslist(ex.get("park"))
    vals = [x.get("ParkingStatus") for x in items]
    parked = sum(1 for v in vals if v == 1) if items and all(v is not None for v in vals) else 0
    act_log, kind = log - parked, "r"
    act_phys = enabled
    if parked and phys:
        act_phys, kind = min(enabled or phys, -(-act_log * phys // log)), "e"
    pl = lambda n, one, many: f"{n} {one if n == 1 else many}"
    text = (pl(act_phys, "núcleo físico", "núcleos físicos") + " · " if act_phys else "") + pl(act_log, "hilo lógico", "hilos lógicos")
    if parked:
        text += f" ({pl(parked, 'aparcado', 'aparcados')})"
    return text + f" · {busy} con carga", kind


def speedtest(cb):
    hdr = {"User-Agent": "Mozilla/5.0"}

    def run():
        down = up = None
        try:
            t = time.time(); n = 0
            with urllib.request.urlopen(urllib.request.Request(
                    "https://speed.cloudflare.com/__down?bytes=25000000", headers=hdr), timeout=20) as r:
                while chunk := r.read(65536):
                    n += len(chunk)
            down = n * 8 / (time.time() - t) / 1e6
        except Exception:
            pass
        try:
            data = os.urandom(4_000_000); t = time.time()
            urllib.request.urlopen(urllib.request.Request("https://speed.cloudflare.com/__up", data=data,
                                                          headers=hdr, method="POST"), timeout=20).read()
            up = len(data) * 8 / (time.time() - t) / 1e6
        except Exception:
            pass
        cb(down, up)
    threading.Thread(target=run, daemon=True).start()


def lvl_color(p):
    return P["ac"] if p < 70 else WARN if p < 90 else BAD


def dur(s):
    s = int(s)
    return f"{s // 86400} d {s % 86400 // 3600} h {s % 3600 // 60} min"


# ───────────────────────── 2) INTERFAZ (estilo macOS) ─────────────────────────
SCALE, FONT = 1.0, "Segoe UI"


def px(n):
    return int(round(n * SCALE))


def F(size, weight="normal"):
    return (FONT, size, weight)


def mix(a, b, t):
    a, b = a.lstrip("#"), b.lstrip("#")
    ca, cb = [int(a[i:i + 2], 16) for i in (0, 2, 4)], [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


def rrect(cv, x1, y1, x2, y2, r, **kw):
    """Rectángulo con esquinas redondeadas reales (arcos de 90°)."""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []
    for cx, cy, a0 in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0), (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
        for k in range(9):
            a = math.radians(a0 + 90 * k / 8)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return cv.create_polygon(pts, **kw)


def tween(w, fn, steps=6, ms=16):
    """Animación suave: llama fn(t) con t de 0 a 1. Sin animaciones, salta directo al final."""
    if not S["anim"]:
        return fn(1.0)

    def go(i):
        try:
            fn(i / steps)
        except tk.TclError:
            return
        if i < steps:
            w.after(ms, go, i + 1)
    go(0)


def icon(cv, name, cx, cy, sz, col, tag="ic"):
    """Iconos minimalistas dibujados con líneas (sin depender de fuentes de iconos)."""
    r, w = sz / 2, max(1.6, sz / 10)
    kw = dict(fill="", outline=col, width=w, tags=tag)
    ln = dict(fill=col, width=w, capstyle="round", joinstyle="round", tags=tag)
    if name == "dash":
        for dx in (-1, 1):
            for dy in (-1, 1):
                x, y = cx + dx * r * .5, cy + dy * r * .5
                rrect(cv, x - r * .38, y - r * .38, x + r * .38, y + r * .38, r * .14, **kw)
    elif name == "bat":
        rrect(cv, cx - r, cy - r * .5, cx + r * .8, cy + r * .5, r * .25, **kw)
        cv.create_line(cx + r * .98, cy - r * .2, cx + r * .98, cy + r * .2, **ln)
        cv.create_rectangle(cx - r * .72, cy - r * .26, cx + r * .1, cy + r * .26, fill=col, outline="", tags=tag)
    elif name == "net":
        for rad in (.45, .85, 1.25):
            cv.create_arc(cx - rad * r, cy + r * .55 - rad * r, cx + rad * r, cy + r * .55 + rad * r,
                          start=45, extent=90, style="arc", outline=col, width=w, tags=tag)
        cv.create_oval(cx - w, cy + r * .55 - w, cx + w, cy + r * .55 + w, fill=col, outline="", tags=tag)
    elif name == "cpu":
        rrect(cv, cx - r * .55, cy - r * .55, cx + r * .55, cy + r * .55, r * .15, **kw)
        cv.create_rectangle(cx - r * .22, cy - r * .22, cx + r * .22, cy + r * .22, fill=col, outline="", tags=tag)
        for p in (-.3, .3):
            cv.create_line(cx + p * r, cy - r * .55, cx + p * r, cy - r * .92, **ln)
            cv.create_line(cx + p * r, cy + r * .55, cx + p * r, cy + r * .92, **ln)
            cv.create_line(cx - r * .55, cy + p * r, cx - r * .92, cy + p * r, **ln)
            cv.create_line(cx + r * .55, cy + p * r, cx + r * .92, cy + p * r, **ln)
    elif name == "ram":
        rrect(cv, cx - r, cy - r * .5, cx + r, cy + r * .3, r * .12, **kw)
        for x in (-.55, -.18, .18, .55):
            cv.create_rectangle(cx + x * r - r * .08, cy - r * .25, cx + x * r + r * .08, cy + r * .1, fill=col, outline="", tags=tag)
        for x in (-.6, -.2, .2, .6):
            cv.create_line(cx + x * r, cy + r * .3, cx + x * r, cy + r * .62, **ln)
    elif name == "disk":
        rrect(cv, cx - r, cy - r * .5, cx + r, cy + r * .5, r * .3, **kw)
        cv.create_line(cx - r, cy + r * .1, cx + r, cy + r * .1, **ln)
        cv.create_oval(cx + r * .5, cy + r * .24, cx + r * .72, cy + r * .46, fill=col, outline="", tags=tag)
    elif name == "live":
        pts = [(-1, 0), (-.5, 0), (-.25, -.8), (.1, .8), (.4, -.2), (.6, 0), (1, 0)]
        cv.create_line(*[c for x, y in pts for c in (cx + x * r, cy + y * r)], **ln)
    elif name == "set":
        for y, kx in ((-.55, -.3), (0, .35), (.55, -.05)):
            cv.create_line(cx - r, cy + y * r, cx + r, cy + y * r, **ln)
            cv.create_oval(cx + kx * r - r * .2, cy + y * r - r * .2, cx + kx * r + r * .2, cy + y * r + r * .2, fill=col, outline="", tags=tag)


class Glass(tk.Canvas):
    """Tarjeta de cristal: esquinas redondeadas, sombra suave, borde fino y reflejo superior.
    El contenido va en .inner. Al pasar el cursor, el borde se ilumina y la sombra gana profundidad."""
    SH = ((4, .05), (3, .08), (2, .12), (1, .16))

    def __init__(s, parent, radius=14, padx=16, pady=14):
        super().__init__(parent, bg=P["bg"], highlightthickness=0, height=px(60))
        s.m, s.r, s.hv, s.ids, s.rect = px(6), px(radius), 0.0, [], None
        s.ox, s.oy = s.m + px(padx), s.m + px(pady)
        s.inner = tk.Frame(s, bg=P["card"])
        s.win = s.create_window(s.ox, s.oy, window=s.inner, anchor="nw")
        s.bind("<Configure>", s._conf)
        s.inner.bind("<Configure>", s._inner)
        s.bind("<Enter>", lambda e: s._hover(1.0))
        s.bind("<Leave>", s._leave)

    def _inner(s, e):
        h = e.height + 2 * s.oy
        if abs(int(float(s.cget("height"))) - h) > 1:
            s.configure(height=h)

    def _conf(s, e):
        s.itemconfigure(s.win, width=max(10, e.width - 2 * s.ox))
        s._paint(e.width, e.height)

    def _paint(s, w, h):
        s.delete("g")
        m = s.m
        if w < 2 * m + 10 or h < 2 * m + 10:
            return
        bg, off = s.cget("bg"), px(3)
        s.ids = [rrect(s, m - i, m - i + off, w - m + i, h - m + i + off, s.r + i, outline="", tags="g",
                       fill=mix(bg, "#000000", min(1, a * (1 + .6 * s.hv) * P["shd"]))) for i, a in s.SH]
        s.rect = rrect(s, m, m, w - m, h - m, s.r, fill=P["card"], width=1, tags="g",
                       outline=mix(P["line"], P["ac"], s.hv * .6))
        s.create_line(m + s.r, m + 1, w - m - s.r, m + 1, fill=mix(P["card"], "#ffffff", P["sheen"]), tags="g")
        s.tag_lower("g")

    def _hover(s, target):
        a = s.hv

        def step(t):
            s.hv = a + (target - a) * t
            if s.rect:
                s.itemconfigure(s.rect, outline=mix(P["line"], P["ac"], s.hv * .6))
                bg = s.cget("bg")
                for i, (_, al) in zip(s.ids, s.SH):
                    s.itemconfigure(i, fill=mix(bg, "#000000", min(1, al * (1 + .6 * s.hv) * P["shd"])))
        tween(s, step, 5, 16)

    def _leave(s, e):
        try:
            w = s.winfo_containing(*s.winfo_pointerxy())
        except Exception:
            w = None
        while w is not None:
            if w is s:
                return
            w = getattr(w, "master", None)
        s._hover(0.0)


class Flow(tk.Frame):
    """Contenedor adaptable: reparte sus elementos en tantas columnas como quepan."""
    def __init__(s, parent, minw):
        super().__init__(parent, bg=P["bg"])
        s.minw, s.items, s.cols = px(minw), [], 0
        s.bind("<Configure>", lambda e: s._lay())

    def add(s, w):
        s.items.append(w)
        s._lay(True)

    def _lay(s, force=False):
        cols = max(1, min(len(s.items) or 1, s.winfo_width() // s.minw))
        if cols == s.cols and not force:
            return
        s.cols = cols
        for c in range(12):
            s.columnconfigure(c, weight=1 if c < cols else 0, uniform="f" if c < cols else "")
        for i, w in enumerate(s.items):
            w.grid(row=i // cols, column=i % cols, sticky="nsew", padx=px(2), pady=px(2))


class Page(tk.Frame):
    """Página con desplazamiento vertical (rueda del ratón) y ancho adaptable."""
    def __init__(s, parent):
        super().__init__(parent, bg=P["bg"])
        s.cv = tk.Canvas(s, bg=P["bg"], highlightthickness=0, yscrollincrement=px(24))
        s.cv.pack(fill="both", expand=True)
        s.body = tk.Frame(s.cv, bg=P["bg"])
        s.win = s.cv.create_window(0, 0, window=s.body, anchor="nw")
        s.cv.bind("<Configure>", lambda e: s.cv.itemconfigure(s.win, width=e.width))
        s.body.bind("<Configure>", lambda e: s.cv.configure(scrollregion=(0, 0, e.width, e.height + px(20))))


class Gauge:
    """Anillo de progreso estilo Apple: trazo fino con extremos redondeados."""
    def __init__(s, parent, label):
        z = s.z = px(132); w = s.w = px(11)
        s.cur = 0
        s.cv = tk.Canvas(parent, width=z, height=z + px(28), bg=P["card"], highlightthickness=0)
        s.box = (w, w, z - w, z - w)
        s.cv.create_oval(*s.box, outline=mix(P["card"], P["tx"], .10), width=w)
        s.arc = s.cv.create_arc(*s.box, start=90, extent=0, style="arc", outline=P["ac"], width=w)
        s.c1 = s.cv.create_oval(0, 0, 0, 0, outline="", state="hidden")
        s.c2 = s.cv.create_oval(0, 0, 0, 0, outline="", state="hidden")
        s.txt = s.cv.create_text(z / 2, z / 2, text="N/D", fill=P["tx"], font=F(20, "bold"))
        s.cv.create_text(z / 2, z + px(13), text=label, fill=P["mut"], font=F(10))

    def _paint(s, v, text, color):
        z, w = s.z, s.w
        s.cv.itemconfig(s.arc, extent=-359.9 * v / 100, outline=color)
        s.cv.itemconfig(s.txt, text=text, fill=P["tx"] if text != "N/D" else P["mut"])
        if v <= .5:
            s.cv.itemconfig(s.c1, state="hidden"); s.cv.itemconfig(s.c2, state="hidden")
            return
        rad, a, hw = (z - 2 * w) / 2, math.radians(90 - 3.6 * v), w / 2
        for item, (x, y) in ((s.c1, (z / 2, w)), (s.c2, (z / 2 + rad * math.cos(a), z / 2 - rad * math.sin(a)))):
            s.cv.coords(item, x - hw, y - hw, x + hw, y + hw)
            s.cv.itemconfig(item, fill=color, state="normal")

    def set(s, pct, text=None, color=None):
        if pct is None:
            s.cur = 0
            return s._paint(0, "N/D", mix(P["card"], P["tx"], .10))
        pct = max(0, min(100, pct))
        text, color, a = text or f"{pct:.0f}%", color or lvl_color(pct), s.cur
        tween(s.cv, lambda t: s._paint(a + (pct - a) * t, text, color), 6, 30)
        s.cur = pct


class Chart:
    def __init__(s, parent, title, key, mx):
        s.key, s.mx, s.last = key, mx, None
        s.f = Glass(parent)
        tk.Label(s.f.inner, text=title, bg=P["card"], fg=P["tx"], font=F(12, "bold"), anchor="w").pack(fill="x")
        s.cv = tk.Canvas(s.f.inner, height=px(110), bg=P["card"], highlightthickness=0)
        s.cv.pack(fill="x", pady=(px(8), 0))
        s.cv.bind("<Configure>", lambda e: s.last is not None and s.draw(s.last))

    def draw(self, data):
        s = self
        s.last, cv = data, s.cv
        cv.delete("all")
        w, h = cv.winfo_width(), px(110)
        if w < 20:
            return
        for i in (1, 2, 3):
            cv.create_line(0, h * i / 4, w, h * i / 4, fill=mix(P["card"], P["tx"], .08))
        if len(data) < 2:
            return cv.create_text(w / 2, h / 2, text="Sin datos suficientes", fill=P["mut"], font=F(10))
        mx = s.mx or max(max(data) * 1.2, 1)
        st = w / (max(len(data), 60) - 1)
        pts = [(i * st, h - 4 - min(v, mx) / mx * (h - 8)) for i, v in enumerate(data)]
        flat = [c for p in pts for c in p]
        cv.create_polygon(pts[0][0], h, *flat, pts[-1][0], h, fill=mix(P["card"], P["ac"], .16), outline="")
        cv.create_line(*flat, fill=P["ac"], width=px(2), smooth=True, capstyle="round", joinstyle="round")
        x, y = pts[-1]
        cv.create_oval(x - px(3), y - px(3), x + px(3), y + px(3), fill=P["ac"], outline=P["card"], width=2)
        cv.create_text(w - 4, px(10), text=f"{data[-1]:.1f}", anchor="e", fill=P["tx"], font=F(10, "bold"))


class Card(Glass):
    def __init__(s, parent, title, rows):
        super().__init__(parent)
        s.title, s.w, s.labels = title, {}, {}
        f = s.inner
        f.columnconfigure(1, weight=1)
        tk.Label(f, text=title, bg=P["card"], fg=P["tx"], font=F(13, "bold"), anchor="w").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, px(6)))
        r = 1
        for i, (k, lab) in enumerate(rows):
            if i:
                tk.Frame(f, height=1, bg=P["line"]).grid(row=r, column=0, columnspan=3, sticky="ew"); r += 1
            tk.Label(f, text=lab, bg=P["card"], fg=P["mut"], font=F(10), anchor="w").grid(row=r, column=0, sticky="w", pady=px(6))
            v = tk.Label(f, text="–", bg=P["card"], fg=P["tx"], anchor="e", justify="right", wraplength=px(200), font=F(10, "bold"))
            v.grid(row=r, column=1, sticky="e", padx=(px(12), px(8)))
            t = tk.Label(f, text="", bg=P["card"], font=F(7, "bold"), anchor="e")
            t.grid(row=r, column=2, sticky="e")
            s.w[k], s.labels[k] = (v, t), lab
            r += 1
        lw = max(tkfont.Font(family=FONT, size=10).measure(lb) for _, lb in rows)
        f.bind("<Configure>", lambda e: [v.config(wraplength=max(px(100), e.width - lw - px(58))) for v, _ in s.w.values()], add="+")

    def set(s, k, val, kind="r"):
        v, t = s.w[k]
        if val is None:
            v.config(text=NA, fg=P["mut"], font=F(10)); t.config(text="")
        else:
            v.config(text=str(val), fg=P["tx"], font=F(10, "bold"))
            t.config(text="" if kind == "w" else "● " + TAGS[kind], fg=P["ok"] if kind == "r" else P["est"])


class Btn(tk.Canvas):
    """Botón estilo macOS: hover, pulsado y deshabilitado con transiciones suaves."""
    def __init__(s, parent, text, command, primary=True, bg=None):
        super().__init__(parent, bg=bg or P["bg"], highlightthickness=0)
        s.text, s.cmd, s.primary, s.state, s.hv, s.down = text, command, primary, "normal", 0.0, False
        s.font = tkfont.Font(family=FONT, size=10, weight="bold")
        s.bind("<Enter>", lambda e: s._h(1.0)); s.bind("<Leave>", lambda e: s._h(0.0))
        s.bind("<ButtonPress-1>", lambda e: s._press(True)); s.bind("<ButtonRelease-1>", s._release)
        s._size()

    def config(s, **kw):
        if "text" in kw: s.text = kw.pop("text")
        if "state" in kw: s.state = kw.pop("state")
        if kw: super().config(**kw)
        s._size()
    configure = config

    def _size(s):
        super().config(width=s.font.measure(s.text) + px(36), height=px(34), cursor="hand2" if s.state == "normal" else "arrow")
        s.draw()

    def draw(s):
        s.delete("all")
        w, h = int(float(s.cget("width"))), int(float(s.cget("height")))
        if s.state != "normal":
            fill, fg = mix(P["bg"], P["mut"], .22), P["mut"]
        elif s.primary:
            fill, fg = mix(P["ac"], "#ffffff" if s.hv else "#000000", .14 * s.hv + (.18 if s.down else 0)), "#ffffff"
        else:
            fill, fg = mix(mix(P["card"], P["tx"], .10), P["tx"], .08 * s.hv + (.1 if s.down else 0)), P["tx"]
        rrect(s, 1, 1, w - 1, h - 1, px(9), fill=fill, outline="")
        s.create_text(w / 2, h / 2 + (1 if s.down else 0), text=s.text, fill=fg, font=s.font)

    def _h(s, t):
        a = s.hv
        tween(s, lambda x: (setattr(s, "hv", a + (t - a) * x), s.draw()), 4, 16)

    def _press(s, v):
        if s.state == "normal":
            s.down = v; s.draw()

    def _release(s, e):
        was = s.down
        s.down = False; s.draw()
        if was and s.state == "normal" and 0 <= e.x <= s.winfo_width() and 0 <= e.y <= s.winfo_height():
            s.cmd()


class Segmented(tk.Canvas):
    """Control segmentado (como en macOS). get() devuelve el valor elegido."""
    def __init__(s, parent, options, value, command=None):
        s.opts, s.val, s.cmd, s.pos = options, value, command, None
        s.font = tkfont.Font(family=FONT, size=10)
        s.ws = [s.font.measure(lab) + px(28) for _, lab in options]
        super().__init__(parent, bg=P["card"], highlightthickness=0, width=sum(s.ws) + px(6), height=px(32), cursor="hand2")
        s.pos = s._x(value)
        s.bind("<Button-1>", s._click)
        s.draw()

    def _x(s, v):
        i = [o[0] for o in s.opts].index(v)
        return px(3) + sum(s.ws[:i])

    def draw(s):
        s.delete("all")
        w, h = int(float(s.cget("width"))), int(float(s.cget("height")))
        rrect(s, 0, 0, w, h, px(9), fill=mix(P["card"], P["tx"], .09), outline="")
        i = [o[0] for o in s.opts].index(s.val)
        rrect(s, s.pos, px(3), s.pos + s.ws[i] if s.pos is not None else 0, h - px(3), px(7), fill=P["seg"], outline=P["line"])
        x = px(3)
        for (v, lab), wd in zip(s.opts, s.ws):
            s.create_text(x + wd / 2, h / 2, text=lab, fill=P["tx"] if v == s.val else P["mut"], font=s.font)
            x += wd

    def _click(s, e):
        x = px(3)
        for (v, _), wd in zip(s.opts, s.ws):
            if x <= e.x < x + wd:
                if v != s.val:
                    a, b = s.pos, s._x(v)
                    s.val = v
                    tween(s, lambda t: (setattr(s, "pos", a + (b - a) * t), s.draw()), 6, 14)
                    if s.cmd: s.cmd()
                return
            x += wd

    def get(s):
        return s.val


class Switch(tk.Canvas):
    """Interruptor estilo iOS/macOS con animación. get() devuelve True/False."""
    def __init__(s, parent, value, command=None):
        s.W, s.H = px(46), px(26)
        super().__init__(parent, bg=P["card"], highlightthickness=0, width=s.W, height=s.H, cursor="hand2")
        s.on, s.cmd, s.t = bool(value), command, 1.0 if value else 0.0
        s.bind("<Button-1>", s._click)
        s.draw()

    def draw(s):
        s.delete("all")
        rrect(s, 0, 0, s.W, s.H, s.H / 2, fill=mix(mix(P["card"], P["mut"], .35), P["ok"], s.t), outline="")
        x = px(2) + (s.W - s.H) * s.t
        s.create_oval(x + 1, px(2) + 1, x + s.H - px(4) + 1, s.H - px(2) + 1, fill=mix(P["card"], "#000000", .25), outline="")
        s.create_oval(x, px(2), x + s.H - px(4), s.H - px(2), fill="#ffffff", outline="")

    def _click(s, e):
        s.on = not s.on
        a, b = s.t, 1.0 if s.on else 0.0
        tween(s, lambda t: (setattr(s, "t", a + (b - a) * t), s.draw()), 6, 14)
        if s.cmd: s.cmd()

    def get(s):
        return s.on


class Topbar(tk.Canvas):
    """Barra superior translúcida estilo macOS con logo, nombre e indicadores de estado."""
    def __init__(s, parent):
        super().__init__(parent, height=px(50), bg=P["top"], highlightthickness=0)
        s.live, s.net, s.bat = 1.0, True, None
        s.f1, s.f2 = tkfont.Font(family=FONT, size=9), tkfont.Font(family=FONT, size=9, weight="bold")
        s.bind("<Configure>", lambda e: s.draw())
        s._pulse()

    def _pulse(s):
        try:
            s.live = .35 if (s.live > .9 and S["anim"]) else 1.0
            s.draw()
            s.after(750, s._pulse)
        except tk.TclError:
            pass

    def pill(s, xr, text, dot):
        h, cy = px(26), px(25)
        w = s.f1.measure(text) + px(34)
        rrect(s, xr - w, cy - h / 2, xr, cy + h / 2, h / 2, fill=mix(P["top"], P["tx"], .08), outline="")
        s.create_oval(xr - w + px(11), cy - px(4), xr - w + px(19), cy + px(4), fill=dot, outline="")
        s.create_text(xr - w + px(26), cy, text=text, anchor="w", fill=P["tx"], font=s.f1)
        return xr - w - px(8)

    def draw(s):
        s.delete("all")
        w, h = s.winfo_width(), px(50)
        s.create_line(0, 1, w, 1, fill=mix(P["top"], "#ffffff", P["sheen"]))
        s.create_line(0, h - 1, w, h - 1, fill=P["line"])
        rrect(s, px(18), px(11), px(46), px(39), px(8), fill=P["ac"], outline="")
        icon(s, "live", px(32), px(25), px(16), "#ffffff")
        s.create_text(px(58), px(18), text="DEVICE MONITOR", anchor="w", fill=P["tx"], font=(FONT, 11, "bold"))
        s.create_text(px(58), px(34), text="Hardware Intelligence", anchor="w", fill=P["mut"], font=(FONT, 9))
        x = w - px(18)
        if s.bat is not None:
            x = s.pill(x, f"Batería {s.bat[0]:.0f}%" + (" · carga" if s.bat[1] else ""), P["ok"] if s.bat[0] > 20 or s.bat[1] else BAD)
        x = s.pill(x, "En línea" if s.net else "Sin conexión", P["ok"] if s.net else BAD)
        s.pill(x, f"En vivo · {S['every']} s", mix(P["top"], P["ok"], s.live))


class Sidebar(tk.Canvas):
    """Barra lateral (lista de secciones) con icono, hover y selector deslizante."""
    def __init__(s, parent, items, command):
        super().__init__(parent, width=px(212), bg=P["side"], highlightthickness=0)
        s.items, s.cmd, s.sel, s.hov = items, command, 0, None
        s.ih, s.gap, s.y0 = px(36), px(4), px(46)
        s.py = s._y(0)
        s.font, s.fontb = tkfont.Font(family=FONT, size=11), tkfont.Font(family=FONT, size=11, weight="bold")
        s.bind("<Configure>", lambda e: s.draw())
        s.bind("<Motion>", s._move); s.bind("<Leave>", lambda e: s._set_hov(None)); s.bind("<Button-1>", s._click)

    def _y(s, i):
        return s.y0 + i * (s.ih + s.gap)

    def _idx(s, y):
        i = (y - s.y0) // (s.ih + s.gap)
        return int(i) if 0 <= i < len(s.items) and (y - s.y0) % (s.ih + s.gap) <= s.ih else None

    def _set_hov(s, i):
        if i != s.hov:
            s.hov = i; s.draw()
        s.config(cursor="hand2" if i is not None else "")

    def _move(s, e):
        s._set_hov(s._idx(e.y))

    def _click(s, e):
        i = s._idx(e.y)
        if i is not None:
            s.cmd(i)

    def select(s, i):
        a, b = s.py, s._y(i)
        s.sel = i
        tween(s, lambda t: (setattr(s, "py", a + (b - a) * t), s.draw()), 7, 14)

    def draw(s):
        s.delete("all")
        w, h = s.winfo_width(), s.winfo_height()
        s.create_line(w - 1, 0, w - 1, h, fill=P["line"])
        s.create_text(px(24), px(26), text="SECCIONES", anchor="w", fill=P["mut"], font=(FONT, 8, "bold"))
        m = px(10)
        rrect(s, m, s.py, w - m - 1, s.py + s.ih, px(9), fill=P["ac"], outline="")
        for i, (name, ic) in enumerate(s.items):
            y, on = s._y(i), i == s.sel
            if i == s.hov and not on:
                rrect(s, m, y, w - m - 1, y + s.ih, px(9), fill=mix(P["side"], P["tx"], .07), outline="")
            col = "#ffffff" if on else P["tx"]
            icon(s, ic, px(32), y + s.ih / 2, px(17), col)
            s.create_text(px(54), y + s.ih / 2, text=name, anchor="w", fill=col, font=s.fontb if on else s.font)
        s.create_text(px(24), h - px(34), text=f"Versión {VERSION}", anchor="w", fill=P["mut"], font=(FONT, 9))
        s.create_text(px(24), h - px(18), text="Datos reales · sin simulación", anchor="w", fill=P["mut"], font=(FONT, 8))


NAV = [("Dashboard", "dash"), ("Batería", "bat"), ("Red", "net"), ("CPU", "cpu"),
       ("RAM", "ram"), ("Almacenamiento", "disk"), ("Tiempo real", "live"), ("Configuración", "set")]


class App:
    def __init__(s):
        global SCALE, FONT
        if os.name == "nt":
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)  # texto nítido en pantallas de alta resolución
            except Exception:
                pass
        s.root = tk.Tk()
        SCALE = max(1.0, s.root.winfo_fpixels("1i") / 96)
        fams = set(tkfont.families())
        FONT = next((f for f in ("SF Pro Display", "SF Pro Text", "Segoe UI Variable Display", "Segoe UI", "Helvetica Neue", "Arial") if f in fams), "Segoe UI")
        s.root.title(APP); s.root.geometry(f"{px(1180)}x{px(800)}"); s.root.minsize(px(940), px(640))
        s.static, s.extra, s.wifi, s.prev, s.test, s.testing = {}, {}, None, None, None, False
        s.H = {k: [] for k in ("cpu", "ram", "bat", "dl", "ul")}
        s.alert = tk.StringVar(); s.report = tk.StringVar(); s.sdone = False
        s.cur = 0
        psutil.cpu_percent()
        s.root.bind_all("<MouseWheel>", lambda e: s.pages[s.cur].cv.yview_scroll(int(-e.delta / 120) * 3, "units"))
        for i in range(len(NAV)):
            s.root.bind(f"<Control-Key-{i + 1}>", lambda e, i=i: s.show(i))
        s.build()
        threading.Thread(target=s.bg, daemon=True).start()
        s.root.after(500, s.tick)

    # --- hilo de fondo: llamadas lentas (PowerShell/netsh) fuera de la interfaz ---
    def bg(s):
        s.static = ps(STATIC_PS, 40) or {}
        s.sdone = True
        i = 0
        while True:
            s.wifi = wifi_info()
            if i % 6 == 0:
                if psutil.sensors_battery():
                    s.extra["bat"] = ps(BAT_PS) or {}
            if i % 2 == 0:
                s.extra["park"] = ps(PARK_PS)
            i += 1
            time.sleep(5)

    # --- ventana: modo oscuro/claro de la barra de título y transparencia ---
    def chrome(s):
        s.root.attributes("-alpha", 0.965 if S["glass"] else 1.0)
        if os.name != "nt":
            return
        try:
            s.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(s.root.winfo_id())
            dark = ctypes.c_int(1 if S["theme"] == "Oscuro" else 0)
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), 4)
            for attr, col in ((35, P["top"]), (36, P["tx"])):
                h = col.lstrip("#")
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(ctypes.c_int(int(h[4:6] + h[2:4] + h[0:2], 16))), 4)
        except Exception:
            pass

    def ui_status(s):
        try:
            b = psutil.sensors_battery()
            s.top.bat = (b.percent, bool(b.power_plugged)) if b else None
            s.top.net = any(st.isup for n, st in psutil.net_if_stats().items() if "loopback" not in n.lower() and n != "lo")
        except Exception:
            pass

    def redraw_charts(s):
        for c in s.charts:
            if c.cv.winfo_ismapped():
                c.draw(s.H[c.key])

    def show(s, i):
        s.cur = i
        s.side.select(i)
        for k, p in enumerate(s.pages):
            if k != i:
                p.place_forget()
        pg = s.pages[i]
        tween(pg, lambda t: pg.place(x=int(px(26) * (1 - t)), y=0, relwidth=1, relheight=1), 6, 14)
        s.root.after(80, s.redraw_charts)

    def page(s, name, subtitle=""):
        pg = Page(s.stage); s.pages.append(pg)
        hdr = tk.Frame(pg.body, bg=P["bg"]); hdr.pack(fill="x", padx=px(24), pady=(px(22), px(8)))
        tk.Label(hdr, text=name, bg=P["bg"], fg=P["tx"], font=F(26, "bold")).pack(anchor="w")
        if subtitle:
            tk.Label(hdr, text=subtitle, bg=P["bg"], fg=P["mut"], font=F(11)).pack(anchor="w")
        wrap = tk.Frame(pg.body, bg=P["bg"]); wrap.pack(fill="x", padx=px(18), pady=(0, px(20)))
        return pg, wrap

    def alert_card(s, parent):
        g = Glass(parent)
        tk.Label(g.inner, text="Estado y alertas", bg=P["card"], fg=P["tx"], font=F(13, "bold"), anchor="w").pack(fill="x", pady=(0, px(6)))
        lb = tk.Label(g.inner, textvariable=s.alert, bg=P["card"], justify="left", anchor="w", wraplength=px(780), font=F(11))
        lb.pack(fill="x")

        def col(*_):
            t = s.alert.get()
            try:
                lb.config(fg=P["ok"] if t.startswith("Sin valores") else P["est"] if t.startswith("Alertas:") else P["mut"] if t.startswith("Alertas desact") else P["tx"])
            except tk.TclError:
                pass
        s.alert.trace_add("write", col); col()
        return g

    def build(s):
        for w in s.root.winfo_children():
            w.destroy()
        s.root.configure(bg=P["bg"])
        s.chrome()
        s.top = Topbar(s.root); s.top.pack(fill="x")
        body = tk.Frame(s.root, bg=P["bg"]); body.pack(fill="both", expand=True)
        s.side = Sidebar(body, NAV, s.show); s.side.pack(side="left", fill="y")
        s.stage = tk.Frame(body, bg=P["bg"]); s.stage.pack(side="left", fill="both", expand=True)
        s.cards, s.gauges, s.charts, s.pages = {}, {}, [], []

        def section(name, sub, gauges=(), cards=(), charts=()):
            pg, wrap = s.page(name, sub)
            if gauges:
                fl = Flow(wrap, 170); fl.pack(fill="x")
                for k, lab in gauges:
                    g = Glass(fl); gg = Gauge(g.inner, lab); gg.cv.pack(); s.gauges[k] = gg; fl.add(g)
            if cards:
                fl = Flow(wrap, 400); fl.pack(fill="x")
                for title, rows in cards:
                    c = Card(fl, title, rows); fl.add(c)
                    for k, _ in rows:
                        s.cards[k] = c
            for title, key, mx in charts:
                ch = Chart(wrap, title, key, mx); ch.f.pack(fill="x", padx=px(2), pady=px(2)); s.charts.append(ch)
            return wrap

        w = section("Dashboard", "Resumen del hardware de tu equipo", [("cpu", "CPU"), ("ram", "RAM"), ("bat", "Batería"), ("dsk", "Disco")],
                    [("Dispositivo", [("model", "Modelo"), ("maker", "Fabricante"), ("os", "Sistema operativo"), ("arch", "Arquitectura"),
                                      ("up", "Tiempo de actividad"), ("state", "Estado del hardware")])])
        s.alert_card(w).pack(fill="x", padx=px(2), pady=px(2))
        section("Batería", "Carga, salud y autonomía", [("bat2", "Carga")],
                [("Batería", [("bl", "Porcentaje"), ("bst", "Estado"), ("brem", "Autonomía estimada"), ("bhealth", "Salud"), ("bfull", "Capacidad máxima"),
                              ("bdes", "Capacidad de diseño"), ("bvolt", "Voltaje"), ("btech", "Tecnología"), ("bcyc", "Ciclos de carga")])],
                [("Nivel de batería (%)", "bat", 100)])
        w = section("Red", "WiFi, tráfico y velocidad", [("dl", "Bajada Mbps"), ("ul", "Subida Mbps")],
                    [("WiFi", [("ssid", "SSID"), ("wst", "Estado"), ("ip", "Dirección IP"), ("mac", "MAC"), ("freq", "Canal"), ("band", "Banda"),
                               ("sig", "Intensidad de señal"), ("rate", "Velocidad de enlace")]),
                     ("Datos móviles / tráfico", [("mtype", "Tipo de red (4G/5G)"), ("mop", "Operador"), ("msig", "Señal móvil"),
                                                  ("mused", "Tráfico desde el arranque")]),
                     ("Prueba de velocidad", [("tdl", "Descarga"), ("tul", "Subida")])],
                    [("Velocidad de descarga en vivo (Mbps)", "dl", None)])
        s.btn = Btn(w, "Probar velocidad (Cloudflare)", s.run_test); s.btn.pack(anchor="w", padx=px(6), pady=px(8))
        section("CPU", "Procesador y rendimiento", [("cpu2", "Uso")],
                [("Procesador", [("c_maker", "Fabricante"), ("c_model", "Modelo"), ("c_arch", "Arquitectura"), ("c_cores", "Núcleos físicos / hilos"),
                                 ("c_fmax", "Frecuencia máxima"), ("c_fcur", "Frecuencia actual"),
                                 ("c_use", "Uso"), ("c_act", "Núcleos activos"), ("c_gpu", "GPU")])],
                [("Uso de CPU (%)", "cpu", 100)])
        section("RAM", "Memoria del sistema", [("ram2", "Uso")],
                [("Memoria", [("r_tot", "Total"), ("r_used", "Utilizada"), ("r_free", "Disponible"), ("r_pct", "Uso"),
                              ("r_type", "Tipo / tecnología"), ("r_freq", "Frecuencia"), ("r_maker", "Fabricante")])],
                [("Uso de RAM (%)", "ram", 100)])
        section("Almacenamiento", "Capacidad y ocupación", [("dsk2", "Ocupación")],
                [("Unidad del sistema", [("s_tot", "Capacidad total"), ("s_used", "Usado"), ("s_free", "Libre"), ("s_pct", "Ocupación"),
                                         ("s_type", "Tipo (NVMe/SSD/HDD)"), ("s_fs", "Sistema de archivos"), ("s_parts", "Particiones")])])
        w = section("Tiempo real", "Gráficos en vivo y diagnóstico", [], [],
                    [("CPU (%)", "cpu", 100), ("RAM (%)", "ram", 100), ("Batería (%)", "bat", 100), ("Red · bajada (Mbps)", "dl", None)])
        s.alert_card(w).pack(fill="x", padx=px(2), pady=px(2))
        Btn(w, "Guardar informe de hardware", s.save_report).pack(anchor="w", padx=px(6), pady=px(8))
        s.settings_tab()
        s.pages[s.cur].place(x=0, y=0, relwidth=1, relheight=1)
        s.side.sel = s.cur
        s.side.py = s.side._y(s.cur)
        s.root.after(120, s.redraw_charts)

    def settings_tab(s):
        pg, wrap = s.page("Configuración", "Apariencia, actualización y alertas")

        def group(title):
            g = Glass(wrap); g.pack(fill="x", padx=px(2), pady=px(2))
            tk.Label(g.inner, text=title, bg=P["card"], fg=P["tx"], font=F(13, "bold"), anchor="w").pack(fill="x", pady=(0, px(4)))
            return g.inner

        def row(parent, text, make, sep=True):
            if sep:
                tk.Frame(parent, height=1, bg=P["line"]).pack(fill="x")
            r = tk.Frame(parent, bg=P["card"]); r.pack(fill="x", pady=px(8))
            tk.Label(r, text=text, bg=P["card"], fg=P["tx"], font=F(11)).pack(side="left")
            w = make(r); w.pack(side="right")
            return w

        def apply(*_):
            retheme = th.get() != S["theme"]
            S.update(theme=th.get(), every=int(ev.get()), anim=an.get(), alerts=al.get(), glass=gl.get())
            try:
                CFG.write_text(json.dumps(S), encoding="utf-8")
            except Exception:
                pass
            if retheme:
                P.clear(); P.update(DARK if S["theme"] == "Oscuro" else LIGHT)
                s.root.after(60, s.build)
            else:
                s.root.attributes("-alpha", 0.965 if S["glass"] else 1.0)
        a = group("Apariencia")
        th = row(a, "Tema", lambda r: Segmented(r, [("Oscuro", "Oscuro"), ("Claro", "Claro")], S["theme"], apply), False)
        gl = row(a, "Efecto cristal (transparencia de la ventana)", lambda r: Switch(r, S["glass"], apply))
        an = row(a, "Animaciones", lambda r: Switch(r, S["anim"], apply))
        b = group("Actualización")
        ev = row(b, "Frecuencia de actualización", lambda r: Segmented(r, [("1", "1 s"), ("2", "2 s"), ("5", "5 s"), ("10", "10 s")], str(S["every"]), apply), False)
        c = group("Alertas")
        al = row(c, "Mostrar alertas de valores anormales", lambda r: Switch(r, S["alerts"], apply), False)
        d = group("Permisos y sensores")
        tk.Label(d, justify="left", anchor="w", wraplength=px(760), bg=P["card"], fg=P["mut"], font=F(10), text=(
            "El programa no envía datos a ningún sitio y no necesita instalación ni permisos especiales. "
            "Solo la prueba de velocidad usa Internet y únicamente cuando pulsas el botón. Etiquetas: REAL = leído del sistema; "
            "ESTIMADO = aproximación; N/D = el equipo no lo permite.")).pack(fill="x")

    # --- acciones ---
    def run_test(s):
        if s.testing:
            return
        s.testing = True; s.btn.config(text="Midiendo…", state="disabled")
        speedtest(lambda d, u: setattr(s, "test", (d, u)))

    def save_report(s):
        lines = [APP, time.strftime("%Y-%m-%d %H:%M:%S"), ""]
        for c in dict.fromkeys(s.cards.values()):
            lines.append(f"[{c.title}]")
            lines += [f"  {c.labels[k]}: {v.cget('text')}" for k, (v, _) in c.w.items()]
        (HOME / "informe_device_monitor.txt").write_text("\n".join(lines), encoding="utf-8")
        s.alert.set(s.alert.get() + f"\nInforme guardado en {HOME / 'informe_device_monitor.txt'}")

    # --- ciclo de actualización ---
    def set(s, k, v, kind="r"):
        s.cards[k].set(k, v, kind)

    def tick(s):
        try:
            if s.root.state() != "iconic":
                s.refresh(); s.ui_status()
        except Exception as e:
            print("refresh:", e)
        s.root.after(int(S["every"]) * 1000, s.tick)

    def refresh(s):
        st, ex, H, g = s.static, s.extra, s.H, s.gauges
        cp, sy, so = first(st.get("cpu")), first(st.get("sys")), first(st.get("os"))
        cpu, vm, fr = psutil.cpu_percent(), psutil.virtual_memory(), psutil.cpu_freq()
        du = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/")
        b, be, alerts = psutil.sensors_battery(), ex.get("bat") or {}, []
        gb = lambda n: f"{n / 2 ** 30:.1f} GB"
        # CPU / RAM / disco
        H["cpu"].append(cpu); H["ram"].append(vm.percent)
        g["cpu"].set(cpu); g["cpu2"].set(cpu); g["ram"].set(vm.percent); g["ram2"].set(vm.percent)
        g["dsk"].set(du.percent); g["dsk2"].set(du.percent)
        if cpu > 90: alerts.append(f"CPU al {cpu:.0f}%")
        if vm.percent > 90: alerts.append(f"RAM al {vm.percent:.0f}%")
        if du.percent > 90: alerts.append(f"Disco del sistema al {du.percent:.0f}%")
        gpus = ", ".join(x.get("Name", "") for x in aslist(st.get("gpu"))) or None
        s.set("c_maker", cp.get("Manufacturer")); s.set("c_model", cp.get("Name")); s.set("c_arch", platform.machine() or None)
        phys, log = psutil.cpu_count(logical=False), psutil.cpu_count()
        s.set("c_cores", f"{phys} físicos / {log} lógicos (hilos)" if phys else f"{log} lógicos (hilos)" if log else None)
        fmax = (fr.max if fr and fr.max else None) or cp.get("MaxClockSpeed")
        s.set("c_fmax", f"{fmax:.0f} MHz" if fmax else None)
        s.set("c_fcur", f"{fr.current:.0f} MHz" if fr else None); s.set("c_use", f"{cpu:.0f} %"); ci = core_info(st, ex, sum(1 for x in psutil.cpu_percent(percpu=True) if x >= 10))
        s.set("c_act", ci[0] if ci else None, ci[1] if ci else "r"); s.set("c_gpu", gpus)
        mems = aslist(st.get("mem"))
        mt = next((MEMTYPE[m["SMBIOSMemoryType"]] for m in mems if m.get("SMBIOSMemoryType") in MEMTYPE), None)
        sp = max([m.get("ConfiguredClockSpeed") or m.get("Speed") or 0 for m in mems] or [0])
        s.set("r_tot", gb(vm.total)); s.set("r_used", gb(vm.used)); s.set("r_free", gb(vm.available)); s.set("r_pct", f"{vm.percent:.0f} %")
        s.set("r_type", mt); s.set("r_freq", f"{sp} MHz" if sp else None)
        mk = ram_makers(st)
        s.set("r_maker", mk or ("Desconocido" if s.sdone else "Detectando…"), "r" if mk else "w")
        disks = "; ".join(f"{d.get('BusType', '')} {d.get('MediaType', '')}".strip() for d in aslist(st.get("disk"))) or None
        mp = os.environ.get("SystemDrive", "C:") + "\\"
        fs = next((p.fstype for p in psutil.disk_partitions() if p.mountpoint.upper() == mp.upper()), None)
        parts = "; ".join(f"{p.device} ({p.fstype})" for p in psutil.disk_partitions() if p.fstype) or None
        s.set("s_tot", gb(du.total)); s.set("s_used", gb(du.used)); s.set("s_free", gb(du.free)); s.set("s_pct", f"{du.percent:.0f} %")
        s.set("s_type", disks); s.set("s_fs", fs); s.set("s_parts", parts)
        # batería
        full, des = be.get("full"), be.get("design")
        health = full / des * 100 if full and des else None
        s.set("bl", f"{b.percent:.0f} %" if b else None)
        s.set("bst", ("Conectado a corriente" if b.power_plugged else "En descarga") if b else None)
        rem = b.secsleft if b and b.secsleft > 0 and not b.power_plugged else None
        s.set("brem", f"{int(rem) // 3600} h {int(rem) % 3600 // 60} min" if rem else None, "e")
        s.set("bhealth", f"{health:.0f} %" if health else None); s.set("bfull", f"{full} mWh" if full else None)
        s.set("bdes", f"{des} mWh" if des else None); s.set("bvolt", f"{be['volt'] / 1000:.2f} V" if be.get("volt") else None)
        s.set("btech", None); s.set("bcyc", be.get("cycles") or None)
        if b:
            H["bat"].append(b.percent)
            col = BAD if b.percent <= 15 and not b.power_plugged else WARN if b.percent <= 30 and not b.power_plugged else P["ac"]
            g["bat"].set(b.percent, color=col); g["bat2"].set(b.percent, color=col)
            if b.percent <= 15 and not b.power_plugged: alerts.append(f"Batería baja ({b.percent:.0f}%)")
            if health and health < 60: alerts.append(f"Salud de batería baja ({health:.0f}%)")
        else:
            g["bat"].set(None); g["bat2"].set(None)
        # red
        io, now, w = psutil.net_io_counters(), time.time(), s.wifi
        if s.prev:
            dt = max(now - s.prev[0], 0.1)
            dl, ul = (io.bytes_recv - s.prev[1]) * 8 / dt / 1e6, (io.bytes_sent - s.prev[2]) * 8 / dt / 1e6
            H["dl"].append(dl); H["ul"].append(ul)
            g["dl"].set(min(dl, 100), f"{dl:.1f}", P["ac"]); g["ul"].set(min(ul, 100), f"{ul:.1f}", P["ac2"])
        s.prev = (now, io.bytes_recv, io.bytes_sent)
        ad = active_adapter(bool(w))
        ch = pick(w, "channel", "canal"); band = pick(w, "band", "banda")
        if not band and ch and ch.isdigit():
            band = "2.4 GHz" if int(ch) <= 14 else "5 GHz"
        s.set("ssid", pick(w, "ssid") if w and "ssid" in w else None); s.set("wst", pick(w, "state", "estado"))
        s.set("ip", ad[1] if ad else None); s.set("mac", ad[2] if ad else None); s.set("freq", ch)
        s.set("band", band, "r" if pick(w, "band", "banda") else "e")
        s.set("sig", pick(w, "signal", "señal")); r = pick(w, "receive", "recepci"); s.set("rate", f"{r} Mbps" if r else None)
        for k in ("mtype", "mop", "msig"): s.set(k, None)
        s.set("mused", gb(io.bytes_recv + io.bytes_sent))
        if s.test:
            d, u = s.test; s.test = None; s.testing = False; s.btn.config(text="Probar velocidad (Cloudflare)", state="normal")
            s.set("tdl", f"{d:.1f} Mbps" if d else None); s.set("tul", f"{u:.1f} Mbps" if u else None)
        # dashboard
        s.set("model", sy.get("Model")); s.set("maker", sy.get("Manufacturer"))
        s.set("os", so.get("Caption") and f"{so['Caption']} ({so.get('Version', '')})" or platform.platform())
        s.set("arch", so.get("OSArchitecture") or platform.machine()); s.set("up", dur(time.time() - psutil.boot_time()))
        s.set("state", "Normal" if not alerts else f"Atención ({len(alerts)} alerta/s)")
        s.alert.set(("Alertas:\n• " + "\n• ".join(alerts)) if alerts and S["alerts"] else
                    ("Sin valores anormales detectados." if S["alerts"] else "Alertas desactivadas."))
        for k in H:
            del H[k][:-300]
        for c in s.charts:
            if c.cv.winfo_ismapped():
                c.draw(H[c.key])


if __name__ == "__main__":
    App().root.mainloop()

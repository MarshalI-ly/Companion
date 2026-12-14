"""Companion Control Panel - local Ollama frontend.
Chat, personality editor (with version history), memory folder, live monitor,
and a GitHub-release self-updater. Only needs Python's standard library."""
import json, os, queue, re, subprocess, sys, threading, time
import urllib.error, urllib.request, webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

APP_VERSION = "0.1.0"
DEFAULT_REPO = "MarshalI-ly/local-companion"   # change in Settings tab
ASSET_NAME = "Companion.exe"                   # file you attach to each GitHub release
OLLAMA = "http://localhost:11434"
UA = {"User-Agent": "CompanionApp", "Content-Type": "application/json"}
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FROZEN = getattr(sys, "frozen", False)
BASE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
MEM_DIR, HIST_DIR, TOOLS_DIR = (os.path.join(BASE, d) for d in ("memory", "history", "tools"))
PERS_FILE = os.path.join(BASE, "personality.md")
CFG_FILE = os.path.join(BASE, "config.json")
for _d in (MEM_DIR, HIST_DIR, TOOLS_DIR):
    os.makedirs(_d, exist_ok=True)

BG, FG, PANEL, ACC = "#1b1c22", "#e8e8ee", "#24262e", "#7c8cff"

DEFAULT_PERSONALITY = """You are a companion AI running locally on the user's PC.
Name: (give yourself one)
Personality: (describe it here - tone, humor, how you talk, how you treat the user)
Rules: (anything you must always / never do)

Edit this file in the Personality tab to change who you are."""

DEFAULTS = {"model": "", "keep_alive_min": 5, "num_ctx": 4096, "temperature": 0.8,
            "history_msgs": 20, "repo": DEFAULT_REPO}
SAVE_RE = re.compile(r"\[\[\s*SAVE\s+([^:\]]+?)\s*:\s*(.+?)\]\]", re.S | re.I)


def read(p, default=""):
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def write(p, s):
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


try:
    CFG = {**DEFAULTS, **json.loads(read(CFG_FILE) or "{}")}
except ValueError:
    CFG = dict(DEFAULTS)
if not os.path.exists(PERS_FILE):
    write(PERS_FILE, DEFAULT_PERSONALITY)
if not os.path.exists(os.path.join(MEM_DIR, "core.md")):
    write(os.path.join(MEM_DIR, "core.md"), "# Core memory (always loaded)\n")


def set_cfg(**kw):
    CFG.update(kw)
    write(CFG_FILE, json.dumps(CFG, indent=2))


def http_json(url, data=None, timeout=10):
    body = json.dumps(data).encode() if data is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, body, UA), timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def keep_alive():
    m = int(CFG["keep_alive_min"])
    return -1 if m < 0 else f"{m}m"


def gpu_stats():
    try:
        o = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
            creationflags=NOWIN).stdout.strip().split("\n")[0]
        u, t, g, tmp, p = [x.strip() for x in o.split(",")]
        return dict(used=float(u), total=float(t), util=g, temp=tmp, power=p)
    except Exception:
        return None


def vt(s):
    n = [int(x) for x in re.findall(r"\d+", s)][:3]
    return tuple(n + [0] * (3 - len(n)))


def clean_name(n):
    return re.sub(r"[^a-z0-9_\-]+", "_", n.strip().lower()).strip("_") or "core"


def save_memory(name, text):
    fn = clean_name(name) + ".md"
    with open(os.path.join(MEM_DIR, fn), "a", encoding="utf-8") as f:
        f.write(f"- ({datetime.now():%Y-%m-%d}) {text.strip()}\n")
    return fn


def build_system(user_text):
    files = sorted(f[:-3] for f in os.listdir(MEM_DIR) if f.endswith(".md"))
    words = set(re.findall(r"[a-z0-9]{4,}", user_text.lower()))
    notes = []
    for stem in files:
        if stem == "core":
            continue
        if words & set(re.findall(r"[a-z0-9]{4,}", stem.replace("_", " "))):
            notes.append(f"## {stem}\n" + read(os.path.join(MEM_DIR, stem + ".md"))[-1500:])
        if len(notes) >= 4:
            break
    return (read(PERS_FILE) + "\n\n# Your memory\n"
            "You have a persistent memory folder on this PC. To remember something, write "
            "[[SAVE name: the fact]] anywhere in your reply. Use name 'core' for important facts you always "
            "need, or a short topic name (e.g. 'user_games') for the rest. The app removes these tags and "
            "writes them to disk. Only save durable things worth remembering, and never mention the tags.\n"
            f"Existing memory files: {', '.join(files)}\n\n## core\n"
            + read(os.path.join(MEM_DIR, "core.md"))[-3000:]
            + ("\n\n# Relevant notes\n" + "\n".join(notes) if notes else ""))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Companion Control Panel v{APP_VERSION}")
        self.geometry("1000x700")
        self.minsize(780, 540)
        self.configure(bg=BG)
        self.q = queue.Queue()
        self.msgs, self.busy, self.tps, self.last_act = [], False, None, time.time()
        self.mem_cur = None
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor=PANEL)
        s.configure("TNotebook.Tab", padding=(14, 6), background=PANEL, foreground=FG)
        s.map("TNotebook.Tab", background=[("selected", ACC)], foreground=[("selected", "#fff")])
        s.configure("TButton", background=PANEL, padding=6)
        s.map("TButton", background=[("active", ACC)])
        self.header()
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        for name, fn in (("Chat", self.tab_chat), ("Personality", self.tab_pers), ("Memory", self.tab_mem),
                         ("Monitor", self.tab_mon), ("Settings", self.tab_set)):
            f = ttk.Frame(nb, padding=8)
            nb.add(f, text=name)
            fn(f)
        self.after(40, self.poll)
        threading.Thread(target=self.monitor_loop, daemon=True).start()
        self.refresh_models()

    # ---------- helpers ----------
    def ui(self, fn):
        self.q.put(fn)

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple):
                    self.append(item[1], "bot")
                else:
                    item()
        except queue.Empty:
            pass
        self.after(40, self.poll)

    def txt(self, parent):
        fr = ttk.Frame(parent)
        t = tk.Text(fr, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", wrap="word",
                    padx=8, pady=6, font=("Segoe UI", 10), undo=True)
        sb = ttk.Scrollbar(fr, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.frame = fr
        return t

    # ---------- header ----------
    def header(self):
        h = ttk.Frame(self)
        h.pack(fill="x", padx=8, pady=8)
        ttk.Label(h, text="Model:").pack(side="left")
        self.model_var = tk.StringVar(value=CFG["model"])
        self.model_box = ttk.Combobox(h, textvariable=self.model_var, width=26, state="readonly")
        self.model_box.pack(side="left", padx=4)
        self.model_box.bind("<<ComboboxSelected>>", lambda e: set_cfg(model=self.model_var.get()))
        ttk.Button(h, text="Refresh", command=self.refresh_models).pack(side="left", padx=2)
        ttk.Button(h, text="Load", command=lambda: self.model_action(True)).pack(side="left", padx=2)
        ttk.Button(h, text="Unload", command=lambda: self.model_action(False)).pack(side="left", padx=2)
        self.status = tk.StringVar(value="connecting...")
        ttk.Label(h, textvariable=self.status).pack(side="left", padx=12)
        ttk.Button(h, text="Check for updates", command=self.check_update).pack(side="right")

    def refresh_models(self):
        def run():
            try:
                names = [m["name"] for m in http_json(OLLAMA + "/api/tags", timeout=4).get("models", [])]
                self.ui(lambda: self.set_models(names))
            except Exception:
                self.ui(lambda: self.status.set("Ollama not reachable - is it running?"))
        threading.Thread(target=run, daemon=True).start()

    def set_models(self, names):
        self.model_box["values"] = names
        if names and CFG["model"] not in names:
            self.model_var.set(names[0])
            set_cfg(model=names[0])

    def model_action(self, load):
        m = self.model_var.get()
        if not m:
            return

        def run():
            try:
                http_json(OLLAMA + "/api/generate", {"model": m, "keep_alive": keep_alive() if load else 0},
                          timeout=300)
                self.last_act = time.time()
            except Exception as e:
                self.ui(lambda: messagebox.showerror("Ollama", str(e)))
        self.status.set(("Loading " if load else "Unloading ") + m + "...")
        threading.Thread(target=run, daemon=True).start()

    # ---------- chat ----------
    def tab_chat(self, f):
        self.chat = self.txt(f)
        self.chat.frame.pack(fill="both", expand=True)
        self.chat.config(state="disabled")
        self.chat.tag_config("user_l", foreground="#8fb4ff", font=("Segoe UI", 10, "bold"))
        self.chat.tag_config("bot_l", foreground="#ffb86b", font=("Segoe UI", 10, "bold"))
        self.chat.tag_config("sys", foreground="#7a7f90", font=("Segoe UI", 9, "italic"))
        self.chat.tag_config("err", foreground="#ff6b6b")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(8, 0))
        self.entry = tk.Entry(row, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", lambda e: self.send())
        ttk.Button(row, text="Send", command=self.send).pack(side="left", padx=4)
        ttk.Button(row, text="Clear", command=self.clear_chat).pack(side="left")

    def append(self, s, tag=None):
        self.chat.config(state="normal")
        self.chat.insert("end", s, tag)
        self.chat.config(state="disabled")
        self.chat.see("end")

    def clear_chat(self):
        self.msgs = []
        self.chat.config(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.config(state="disabled")

    def send(self):
        text = self.entry.get().strip()
        model = self.model_var.get()
        if not text or self.busy:
            return
        if not model:
            messagebox.showinfo("No model", "Pick a model first (is Ollama running?).")
            return
        self.entry.delete(0, "end")
        self.append("You: ", "user_l")
        self.append(text + "\n")
        self.msgs.append({"role": "user", "content": text})
        self.append("AI: ", "bot_l")
        self.chat.mark_set("reply", "end-1c")
        self.chat.mark_gravity("reply", "left")
        self.busy = True
        threading.Thread(target=self.worker, args=(model, text), daemon=True).start()

    def worker(self, model, user_text):
        full = ""
        try:
            msgs = [{"role": "system", "content": build_system(user_text)}] + self.msgs[-int(CFG["history_msgs"]):]
            body = {"model": model, "messages": msgs, "stream": True, "keep_alive": keep_alive(),
                    "options": {"num_ctx": int(CFG["num_ctx"]), "temperature": float(CFG["temperature"])}}
            req = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(), UA)
            with urllib.request.urlopen(req, timeout=300) as r:
                for line in r:
                    if not line.strip():
                        continue
                    j = json.loads(line)
                    tok = j.get("message", {}).get("content", "")
                    if tok:
                        full += tok
                        self.q.put(("tok", tok))
                    if j.get("done") and j.get("eval_count") and j.get("eval_duration"):
                        self.tps = j["eval_count"] / (j["eval_duration"] / 1e9)
        except Exception as e:
            self.ui(lambda: self.fail(str(e)))
            return
        self.ui(lambda: self.finish(full))

    def fail(self, e):
        self.append(f"\n[error: {e}]\n", "err")
        self.busy = False

    def finish(self, full):
        saves = SAVE_RE.findall(full)
        clean = SAVE_RE.sub("", full).strip()
        self.chat.config(state="normal")
        self.chat.delete("reply", "end-1c")
        self.chat.insert("end", clean + "\n")
        for name, text in saves:
            fn = save_memory(name, text)
            self.chat.insert("end", f"[memory saved -> {fn}]\n", "sys")
        self.chat.insert("end", "\n")
        self.chat.config(state="disabled")
        self.chat.see("end")
        self.msgs.append({"role": "assistant", "content": clean})
        self.busy = False
        self.last_act = time.time()
        if saves:
            self.refresh_mem(self.mem_cur)

    # ---------- personality ----------
    def tab_pers(self, f):
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Save", command=self.save_pers).pack(side="left")
        ttk.Label(bar, text="   Version history:").pack(side="left")
        self.ver_var = tk.StringVar()
        self.ver_box = ttk.Combobox(bar, textvariable=self.ver_var, width=34, state="readonly")
        self.ver_box.pack(side="left", padx=4)
        ttk.Button(bar, text="Restore selected", command=self.restore_pers).pack(side="left")
        self.pers = self.txt(f)
        self.pers.frame.pack(fill="both", expand=True)
        self.pers.insert("1.0", read(PERS_FILE))
        self.refresh_versions()

    def write_pers(self, text):
        old = read(PERS_FILE)
        if old and old != text:
            write(os.path.join(HIST_DIR, f"personality_{datetime.now():%Y%m%d_%H%M%S}.md"), old)
        write(PERS_FILE, text)
        self.refresh_versions()

    def save_pers(self):
        self.write_pers(self.pers.get("1.0", "end-1c"))
        self.status.set("Personality saved")

    def refresh_versions(self):
        v = sorted((f for f in os.listdir(HIST_DIR) if f.startswith("personality_")), reverse=True)
        self.ver_box["values"] = v

    def restore_pers(self):
        sel = self.ver_var.get()
        if not sel:
            return
        text = read(os.path.join(HIST_DIR, sel))
        self.write_pers(text)
        self.pers.delete("1.0", "end")
        self.pers.insert("1.0", text)
        self.status.set("Restored " + sel)

    # ---------- memory ----------
    def tab_mem(self, f):
        left = ttk.Frame(f)
        left.pack(side="left", fill="y", padx=(0, 8))
        self.mem_list = tk.Listbox(left, width=24, bg=PANEL, fg=FG, selectbackground=ACC, relief="flat",
                                   exportselection=False, font=("Segoe UI", 10))
        self.mem_list.pack(fill="y", expand=True)
        self.mem_list.bind("<<ListboxSelect>>", self.mem_open)
        ttk.Button(left, text="New file", command=self.mem_new).pack(fill="x", pady=2)
        ttk.Button(left, text="Delete", command=self.mem_delete).pack(fill="x", pady=2)
        ttk.Button(left, text="Open folder", command=lambda: os.startfile(MEM_DIR)
                   if hasattr(os, "startfile") else None).pack(fill="x", pady=2)
        right = ttk.Frame(f)
        right.pack(side="left", fill="both", expand=True)
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Save file", command=self.mem_save).pack(side="left")
        self.mem_lbl = tk.StringVar(value="select a file")
        ttk.Label(bar, textvariable=self.mem_lbl).pack(side="left", padx=10)
        self.mem_text = self.txt(right)
        self.mem_text.frame.pack(fill="both", expand=True)
        self.refresh_mem("core.md")

    def refresh_mem(self, select=None):
        files = sorted(f for f in os.listdir(MEM_DIR) if f.endswith(".md"))
        self.mem_list.delete(0, "end")
        for f in files:
            self.mem_list.insert("end", f)
        if select in files:
            i = files.index(select)
            self.mem_list.selection_set(i)
            self.mem_open()

    def mem_open(self, e=None):
        sel = self.mem_list.curselection()
        if not sel:
            return
        self.mem_cur = self.mem_list.get(sel[0])
        self.mem_text.delete("1.0", "end")
        self.mem_text.insert("1.0", read(os.path.join(MEM_DIR, self.mem_cur)))
        self.mem_lbl.set(self.mem_cur)

    def mem_save(self):
        if self.mem_cur:
            write(os.path.join(MEM_DIR, self.mem_cur), self.mem_text.get("1.0", "end-1c"))
            self.mem_lbl.set(self.mem_cur + "  (saved)")

    def mem_new(self):
        n = simpledialog.askstring("New memory file", "Name (letters/numbers):", parent=self)
        if n:
            fn = clean_name(n) + ".md"
            p = os.path.join(MEM_DIR, fn)
            if not os.path.exists(p):
                write(p, "")
            self.refresh_mem(fn)

    def mem_delete(self):
        if self.mem_cur and messagebox.askyesno("Delete", f"Delete {self.mem_cur}?"):
            os.remove(os.path.join(MEM_DIR, self.mem_cur))
            self.mem_cur = None
            self.mem_text.delete("1.0", "end")
            self.refresh_mem()

    # ---------- monitor ----------
    def tab_mon(self, f):
        self.mon = tk.Label(f, text="...", justify="left", anchor="nw", bg=BG, fg=FG, font=("Consolas", 11))
        self.mon.pack(fill="both", expand=True, padx=8, pady=8)
        self.vbar = ttk.Progressbar(f, maximum=100)
        self.vbar.pack(fill="x", padx=8, pady=8)

    def monitor_loop(self):
        while True:
            info = {"up": False, "ps": [], "gpu": gpu_stats()}
            try:
                info["ps"] = http_json(OLLAMA + "/api/ps", timeout=3).get("models", [])
                info["up"] = True
            except Exception:
                pass
            self.ui(lambda i=info: self.show_monitor(i))
            time.sleep(2)

    def show_monitor(self, i):
        L = ["Ollama: " + ("online" if i["up"] else "OFFLINE")]
        for m in i["ps"]:
            L.append(f"Loaded: {m['name']}   VRAM {m.get('size_vram', 0) / 1e9:.1f} GB   "
                     f"unloads at {m.get('expires_at', '?')[11:19]}")
        if i["up"] and not i["ps"]:
            L.append("Loaded: nothing (model asleep)")
        g = i["gpu"]
        if g:
            L.append(f"GPU VRAM: {g['used'] / 1024:.1f} / {g['total'] / 1024:.1f} GB")
            L.append(f"GPU load: {g['util']}%   Temp: {g['temp']} C   Power: {g['power']} W")
            self.vbar["value"] = 100 * g["used"] / g["total"]
        else:
            L.append("GPU: nvidia-smi not found")
        L.append("Last reply speed: " + (f"{self.tps:.1f} tokens/s" if self.tps else "-"))
        idle = int(time.time() - self.last_act)
        L.append(f"Idle: {idle // 60}m {idle % 60}s")
        L.append(f"Data folder: {BASE}")
        self.mon.config(text="\n\n".join(L))
        if i["up"]:
            self.status.set("Ollama online - " + (", ".join(m["name"] for m in i["ps"]) + " loaded"
                                                  if i["ps"] else "model asleep"))
        else:
            self.status.set("Ollama offline")

    # ---------- settings + updates ----------
    def tab_set(self, f):
        fields = [("Unload after idle (minutes, -1 = never)", "keep_alive_min"),
                  ("Context length (num_ctx)", "num_ctx"), ("Temperature", "temperature"),
                  ("Chat messages sent as history", "history_msgs"),
                  ("GitHub repo for updates (owner/name)", "repo")]
        self.setv = {}
        for r, (lab, key) in enumerate(fields):
            ttk.Label(f, text=lab).grid(row=r, column=0, sticky="w", pady=5, padx=6)
            v = tk.StringVar(value=str(CFG[key]))
            ttk.Entry(f, textvariable=v, width=34).grid(row=r, column=1, sticky="w")
            self.setv[key] = v
        ttk.Button(f, text="Save settings", command=self.save_settings).grid(row=len(fields), column=1,
                                                                             sticky="w", pady=8)
        ttk.Label(f, text=f"Version {APP_VERSION}  -  " +
                  ("installed exe" if FROZEN else "running from source")).grid(
            row=len(fields) + 1, column=0, columnspan=2, sticky="w", padx=6, pady=(14, 4))
        self.dl_bar = ttk.Progressbar(f, maximum=100, length=320)
        self.dl_bar.grid(row=len(fields) + 2, column=0, columnspan=2, sticky="w", padx=6)

    def save_settings(self):
        try:
            v = self.setv
            set_cfg(keep_alive_min=int(v["keep_alive_min"].get()), num_ctx=int(v["num_ctx"].get()),
                    temperature=float(v["temperature"].get()), history_msgs=int(v["history_msgs"].get()),
                    repo=v["repo"].get().strip())
            self.status.set("Settings saved")
        except ValueError:
            messagebox.showerror("Settings", "Numbers only in the numeric fields.")

    def check_update(self):
        self.status.set("Checking GitHub...")
        threading.Thread(target=self._check_update, daemon=True).start()

    def _check_update(self):
        repo = CFG["repo"].strip()
        info = lambda m: self.ui(lambda: messagebox.showinfo("Update", m))
        try:
            rel = http_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout=15)
        except urllib.error.HTTPError as e:
            info(f"No release found for {repo}." if e.code == 404 else f"GitHub error {e.code}")
            return
        except Exception as e:
            info(f"Couldn't reach GitHub: {e}")
            return
        tag = rel.get("tag_name", "")
        if vt(tag) <= vt(APP_VERSION):
            info(f"You're up to date (v{APP_VERSION}).")
            return
        asset = next((a for a in rel.get("assets", []) if a["name"].lower() == ASSET_NAME.lower()), None)
        if not asset:
            info(f"{tag} exists but has no {ASSET_NAME} attached.")
            return
        self.ui(lambda: self.confirm_update(tag, rel, asset["browser_download_url"]))

    def confirm_update(self, tag, rel, url):
        notes = (rel.get("body") or "")[:400]
        if not FROZEN:
            if messagebox.askyesno("Update available", f"{tag} is out (you run from source).\n"
                                   "Open the release page?"):
                webbrowser.open(rel.get("html_url", ""))
            return
        if messagebox.askyesno("Update available", f"Update to {tag}?\n\n{notes}\n\nThe app will restart."):
            threading.Thread(target=self._download, args=(url,), daemon=True).start()

    def _download(self, url):
        dest = os.path.join(BASE, "Companion_new.exe")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "CompanionApp"}),
                                        timeout=60) as r, open(dest, "wb") as f:
                total, got = int(r.headers.get("Content-Length") or 0), 0
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        self.ui(lambda p=100 * got / total: self.dl_bar.configure(value=p))
            if os.path.getsize(dest) < 1_000_000:
                raise RuntimeError("downloaded file looks too small")
        except Exception as e:
            self.ui(lambda: messagebox.showerror("Update failed", str(e)))
            return
        self.ui(lambda: self.apply_update(dest))

    def apply_update(self, dest):
        cur, bat = sys.executable, os.path.join(BASE, "_update.bat")
        write(bat, f'''@echo off
set /a n=0
:retry
ping -n 2 127.0.0.1 >nul
move /y "{dest}" "{cur}" >nul 2>&1
if not errorlevel 1 goto done
set /a n+=1
if %n% lss 40 goto retry
exit
:done
start "" "{cur}"
del "%~f0"
''')
        env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEI", "_PYI"))}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen(["cmd", "/c", bat], creationflags=NOWIN | 0x200, close_fds=True, env=env)
        self.destroy()


if __name__ == "__main__":
    App().mainloop()

"""
VX Launcher - Red/Black edition
--------------------------------
Install:  python -m pip install minecraft-launcher-lib customtkinter
Run:      python vx.py
Build:    python -m pip install pyinstaller
          pyinstaller --onefile --noconsole --collect-all customtkinter vx.py
"""

import hashlib
import json
import math
import os
import random
import subprocess
import threading
import time
import tkinter as tk
import uuid
import webbrowser
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk
import minecraft_launcher_lib as mll

APP_NAME = "VX Launcher"
APP_DIR = Path.home() / ".custom_launcher"
CONFIG_FILE = APP_DIR / "config.json"
MC_DIR = APP_DIR / "minecraft"
REDIRECT_URI = "https://login.live.com/oauth20_desktop.srf"

# ---- red / black theme ----
BG = "#07070a"
SIDEBAR = "#0c0c10"
CARD = "#121217"
CARD_HOVER = "#1d1d26"
FIELD = "#0a0a0e"
ACCENT = "#e11d2e"
ACCENT_HOVER = "#ff2d40"
ACCENT_DARK = "#7a0f19"
ACTIVE_BG = "#1c0a0e"
MUTED = "#8a8a96"
TEXT = "#f2f2f5"
EMBER_COLORS = ["#ff2d40", "#e11d2e", "#ff6a3d", "#b3121f", "#ff8a5c"]

DEFAULT_CONFIG = {
    "profiles": {"Default": {"version": "", "ram_mb": 4096, "username": "Player", "jvm_args": ""}},
    "last_profile": "Default",
    "mode": "Offline",
    "azure_client_id": "",
    "microsoft": None,
}


def load_config():
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if CONFIG_FILE.exists():
        try:
            return {**DEFAULT_CONFIG, **json.loads(CONFIG_FILE.read_text())}
        except Exception:
            pass
    return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))


def offline_uuid(name):
    digest = hashlib.md5(f"OfflinePlayer:{name}".encode()).digest()
    return str(uuid.UUID(bytes=digest, version=3))


def lerp_color(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(a[i] + (b[i] - a[i]) * t):02x}" for i in range(3))


class VersionPicker(ctk.CTkToplevel):
    """Searchable version list popup."""

    def __init__(self, master, versions, on_pick):
        super().__init__(master)
        self.title("Choose version")
        self.geometry("360x480")
        self.configure(fg_color=BG)
        self.transient(master)
        self.after(150, self.grab_set)
        self.versions, self.on_pick = versions, on_pick

        self.search = ctk.CTkEntry(self, placeholder_text="Search versions…", height=40,
                                   fg_color=CARD, border_color=ACCENT_DARK, border_width=1,
                                   corner_radius=10)
        self.search.pack(fill="x", padx=14, pady=(14, 8))
        self.search.bind("<KeyRelease>", lambda e: self._fill())
        self.search.focus()
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent",
                                           scrollbar_button_color=ACCENT_DARK,
                                           scrollbar_button_hover_color=ACCENT)
        self.list.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        self._fill()

    def _fill(self):
        for w in self.list.winfo_children():
            w.destroy()
        q = self.search.get().strip().lower()
        shown = [v for v in self.versions if q in v.lower()][:80]
        if not shown:
            ctk.CTkLabel(self.list, text="No matches", text_color=MUTED).pack(pady=20)
        for v in shown:
            ctk.CTkButton(self.list, text=v, anchor="w", height=34, fg_color="transparent",
                          hover_color=ACTIVE_BG, text_color=TEXT, corner_radius=8,
                          command=lambda v=v: self._pick(v)).pack(fill="x", pady=1)

    def _pick(self, v):
        self.on_pick(v)
        self.destroy()


class Launcher(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title(APP_NAME)
        self.geometry("960x620")
        self.minsize(860, 560)
        self.configure(fg_color=BG)

        self.cfg = load_config()
        self.current_profile = self.cfg["last_profile"]
        if self.current_profile not in self.cfg["profiles"]:
            self.current_profile = next(iter(self.cfg["profiles"]))
        self.all_versions = []
        self.version = ""
        self.busy = False
        self._max = 1
        self.embers = []
        self.banner_w, self.banner_h = 600, 190

        self.user_var = ctk.StringVar()
        self.jvm_var = ctk.StringVar()
        self.ram_var = ctk.IntVar(value=4096)
        self.mode_var = ctk.StringVar(value=self.cfg.get("mode", "Offline"))
        self.snap_var = ctk.BooleanVar(value=False)

        self._build_sidebar()
        self._build_pages()
        self._load_profile()
        self.show_page("Play")
        self._tick_embers()
        threading.Thread(target=self._fetch_versions, daemon=True).start()

    # ================= layout =================
    def _build_sidebar(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        sb = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color=SIDEBAR)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)

        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(anchor="w", padx=24, pady=(30, 30))
        ctk.CTkLabel(logo, text="VX", font=ctk.CTkFont(size=40, weight="bold"),
                     text_color=ACCENT).pack(anchor="w")
        ctk.CTkLabel(logo, text="L A U N C H E R", font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=MUTED).pack(anchor="w")
        ctk.CTkFrame(logo, height=3, width=46, fg_color=ACCENT, corner_radius=2).pack(
            anchor="w", pady=(10, 0))

        self.nav = {}
        for name, icon in (("Play", "▶"), ("Profile", "☰"), ("Account", "◉"), ("Console", "▤")):
            b = ctk.CTkButton(sb, text=f"   {icon}    {name}", anchor="w", height=46,
                              corner_radius=10, fg_color="transparent", hover_color=ACTIVE_BG,
                              text_color=MUTED, font=ctk.CTkFont(size=15, weight="bold"),
                              command=lambda n=name: self.show_page(n))
            b.pack(fill="x", padx=14, pady=3)
            self.nav[name] = b

        self.acct_chip = ctk.CTkLabel(sb, text="", text_color=MUTED, font=ctk.CTkFont(size=12))
        self.acct_chip.pack(side="bottom", anchor="w", padx=24, pady=22)

    def _build_pages(self):
        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=0, column=1, sticky="nsew", padx=28, pady=26)
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.pages = {}
        for name, builder in (("Play", self._page_play), ("Profile", self._page_profile),
                              ("Account", self._page_account), ("Console", self._page_console)):
            f = ctk.CTkFrame(host, fg_color="transparent")
            f.grid(row=0, column=0, sticky="nsew")
            builder(f)
            self.pages[name] = f

    def show_page(self, name):
        self.pages[name].tkraise()
        for n, b in self.nav.items():
            active = n == name
            b.configure(fg_color=ACTIVE_BG if active else "transparent",
                        text_color=ACCENT_HOVER if active else MUTED)
        self._update_summary()

    @staticmethod
    def _heading(parent, title, sub):
        ctk.CTkLabel(parent, text=title.upper(), font=ctk.CTkFont(size=26, weight="bold"),
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(parent, text=sub, font=ctk.CTkFont(size=13),
                     text_color=MUTED).pack(anchor="w", pady=(2, 16))

    def _field_label(self, parent, text, top=18):
        ctk.CTkLabel(parent, text=text.upper(), text_color=MUTED,
                     font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=26, pady=(top, 5))

    # ---------- Play ----------
    def _page_play(self, p):
        self._heading(p, "Play", "Pick a version and jump in.")
        hero = ctk.CTkFrame(p, corner_radius=18, fg_color=CARD, border_width=1,
                            border_color="#24161a")
        hero.pack(fill="both", expand=True)

        # animated banner
        self.banner = tk.Canvas(hero, height=self.banner_h, bg=CARD, highlightthickness=0)
        self.banner.pack(fill="x", padx=14, pady=14)
        self.banner.bind("<Configure>", self._on_banner_resize)
        self.banner_title = self.banner.create_text(
            28, self.banner_h - 78, anchor="w", text="MINECRAFT", fill=TEXT,
            font=("Segoe UI", 34, "bold"))
        self.banner_sub = self.banner.create_text(
            30, self.banner_h - 38, anchor="w", text="", fill=ACCENT_HOVER,
            font=("Segoe UI", 13, "bold"))
        self._draw_gradient()
        for _ in range(45):
            self._spawn_ember(initial=True)

        row = ctk.CTkFrame(hero, fg_color="transparent")
        row.pack(anchor="w", padx=26, pady=(4, 0))
        self.version_btn = ctk.CTkButton(
            row, text="Loading…  ▾", width=200, height=44, corner_radius=10, fg_color=FIELD,
            border_width=1, border_color=ACCENT_DARK, hover_color=ACTIVE_BG, text_color=TEXT,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._open_picker)
        self.version_btn.pack(side="left")
        ctk.CTkSwitch(row, text="Snapshots", variable=self.snap_var, text_color=MUTED,
                      progress_color=ACCENT, button_color=TEXT,
                      button_hover_color=ACCENT_HOVER).pack(side="left", padx=24)

        bottom = ctk.CTkFrame(hero, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=26, pady=(0, 26))
        self.status = ctk.CTkLabel(bottom, text="Loading versions…", text_color=MUTED, anchor="w")
        self.status.pack(fill="x")
        self.progress = ctk.CTkProgressBar(bottom, height=8, progress_color=ACCENT, fg_color=FIELD)
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(6, 16))
        self.play_btn = ctk.CTkButton(
            bottom, text="PLAY", height=58, corner_radius=14,
            font=ctk.CTkFont(size=22, weight="bold"), fg_color=ACCENT,
            hover_color=ACCENT_HOVER, text_color="#ffffff", command=self._play)
        self.play_btn.pack(fill="x")

    # ----- banner animation -----
    def _on_banner_resize(self, e):
        self.banner_w, self.banner_h = max(e.width, 100), max(e.height, 100)
        self.banner.coords(self.banner_title, 28, self.banner_h - 78)
        self.banner.coords(self.banner_sub, 30, self.banner_h - 38)
        self._draw_gradient()

    def _draw_gradient(self):
        c, w, h = self.banner, self.banner_w, self.banner_h
        c.delete("grad")
        step = 4
        n = max(h // step, 1)
        for i in range(n + 1):
            t = i / n
            color = lerp_color("#0a0709", "#6b0d18", t ** 1.7)
            c.create_rectangle(0, i * step, w, i * step + step, fill=color, outline="", tags="grad")
        c.tag_lower("grad")

    def _spawn_ember(self, initial=False):
        w, h = self.banner_w, self.banner_h
        size = random.uniform(1.5, 4.0)
        x = random.uniform(0, w)
        y = random.uniform(0, h) if initial else h + random.uniform(0, 20)
        item = self.banner.create_oval(x, y, x + size, y + size, outline="",
                                       fill=random.choice(EMBER_COLORS))
        self.embers.append({"id": item, "x": x, "y": y, "s": size,
                            "vy": random.uniform(0.5, 1.8), "ph": random.uniform(0, 6.28),
                            "amp": random.uniform(0.2, 0.8)})
        self.banner.tag_raise(self.banner_title)
        self.banner.tag_raise(self.banner_sub)

    def _tick_embers(self):
        t = time.time()
        h = self.banner_h
        for e in self.embers:
            e["y"] -= e["vy"]
            e["x"] += math.sin(t * 2 + e["ph"]) * e["amp"]
            if e["y"] < -10:
                e["y"] = h + random.uniform(0, 20)
                e["x"] = random.uniform(0, self.banner_w)
            self.banner.coords(e["id"], e["x"], e["y"], e["x"] + e["s"], e["y"] + e["s"])
        self.after(40, self._tick_embers)

    # ---------- Profile ----------
    def _page_profile(self, p):
        self._heading(p, "Profile", "Each profile remembers its own version, name and memory.")
        card = ctk.CTkScrollableFrame(p, corner_radius=18, fg_color=CARD, border_width=1,
                                      border_color="#24161a", scrollbar_button_color=ACCENT_DARK,
                                      scrollbar_button_hover_color=ACCENT)
        card.pack(fill="both", expand=True)

        self._field_label(card, "Profile", top=22)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=26)
        self.profile_menu = ctk.CTkOptionMenu(
            row, values=list(self.cfg["profiles"]), width=260, height=40, fg_color=FIELD,
            button_color=ACCENT_DARK, button_hover_color=ACCENT, dropdown_fg_color=CARD,
            dropdown_hover_color=ACTIVE_BG, command=self._switch_profile)
        self.profile_menu.set(self.current_profile)
        self.profile_menu.pack(side="left")
        ctk.CTkButton(row, text="+ New", width=84, height=40, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self._new_profile).pack(side="left", padx=(12, 6))
        ctk.CTkButton(row, text="Delete", width=84, height=40, fg_color="transparent",
                      border_width=1, border_color=ACCENT_DARK, hover_color=ACTIVE_BG,
                      command=self._delete_profile).pack(side="left")

        self._field_label(card, "Username (offline mode)")
        ctk.CTkEntry(card, textvariable=self.user_var, width=300, height=40, fg_color=FIELD,
                     border_color=ACCENT_DARK, border_width=1).pack(anchor="w", padx=26)

        self._field_label(card, "Memory")
        rrow = ctk.CTkFrame(card, fg_color="transparent")
        rrow.pack(fill="x", padx=26)
        ctk.CTkSlider(rrow, from_=1024, to=16384, number_of_steps=60, variable=self.ram_var,
                      width=340, progress_color=ACCENT, button_color=ACCENT_HOVER,
                      button_hover_color="#ffffff", fg_color=FIELD,
                      command=self._on_ram).pack(side="left")
        self.ram_label = ctk.CTkLabel(rrow, text="4096 MB", text_color=TEXT, width=90,
                                      font=ctk.CTkFont(weight="bold"))
        self.ram_label.pack(side="left", padx=14)

        self._field_label(card, "Extra JVM arguments (optional)")
        ctk.CTkEntry(card, textvariable=self.jvm_var, width=460, height=40, fg_color=FIELD,
                     border_color=ACCENT_DARK, border_width=1,
                     placeholder_text="-XX:+UseG1GC -XX:MaxGCPauseMillis=50").pack(
            anchor="w", padx=26, pady=(0, 26))

    # ---------- Account ----------
    def _page_account(self, p):
        self._heading(p, "Account", "Offline works instantly. Microsoft is needed for online servers.")
        card = ctk.CTkFrame(p, corner_radius=18, fg_color=CARD, border_width=1,
                            border_color="#24161a")
        card.pack(fill="x")

        self._field_label(card, "Sign-in mode", top=22)
        ctk.CTkSegmentedButton(card, values=["Offline", "Microsoft"], variable=self.mode_var,
                               width=280, height=40, selected_color=ACCENT,
                               selected_hover_color=ACCENT_HOVER, unselected_color=FIELD,
                               unselected_hover_color=ACTIVE_BG, text_color="#ffffff",
                               command=self._on_mode).pack(anchor="w", padx=26)

        self.ms_status = ctk.CTkLabel(card, text="", text_color=TEXT)
        self.ms_status.pack(anchor="w", padx=26, pady=(22, 8))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=26)
        ctk.CTkButton(row, text="Log in with Microsoft", height=40, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self._microsoft_login).pack(side="left")
        ctk.CTkButton(row, text="Log out", height=40, width=90, fg_color="transparent",
                      border_width=1, border_color=ACCENT_DARK, hover_color=ACTIVE_BG,
                      command=self._microsoft_logout).pack(side="left", padx=10)

        self._field_label(card, "Azure client ID (needed once for Microsoft login)")
        self.cid_entry = ctk.CTkEntry(card, width=440, height=40, fg_color=FIELD,
                                      border_color=ACCENT_DARK, border_width=1,
                                      placeholder_text="paste client ID")
        self.cid_entry.pack(anchor="w", padx=26, pady=(0, 26))
        if self.cfg.get("azure_client_id"):
            self.cid_entry.insert(0, self.cfg["azure_client_id"])

    # ---------- Console ----------
    def _page_console(self, p):
        self._heading(p, "Console", "Live game output and launcher messages.")
        self.console = ctk.CTkTextbox(p, fg_color=FIELD, border_width=1, border_color="#24161a",
                                      text_color="#d9d9e0", corner_radius=14,
                                      font=ctk.CTkFont(family="Consolas", size=12),
                                      scrollbar_button_color=ACCENT_DARK,
                                      scrollbar_button_hover_color=ACCENT)
        self.console.pack(fill="both", expand=True)
        self.console.configure(state="disabled")
        ctk.CTkButton(p, text="Clear", width=80, height=32, fg_color="transparent",
                      border_width=1, border_color=ACCENT_DARK, hover_color=ACTIVE_BG,
                      command=self._clear_console).pack(anchor="e", pady=(10, 0))

    def log(self, text):
        def _do():
            self.console.configure(state="normal")
            self.console.insert("end", text if text.endswith("\n") else text + "\n")
            self.console.see("end")
            self.console.configure(state="disabled")
        self.after(0, _do)

    def _clear_console(self):
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")

    # ================= state helpers =================
    def _ram(self):
        return int(round(self.ram_var.get() / 256) * 256)

    def _on_ram(self, _=None):
        self.ram_label.configure(text=f"{self._ram()} MB")
        self._update_summary()

    def _update_summary(self):
        if not hasattr(self, "ms_status"):
            return
        self.banner.itemconfigure(self.banner_title, text=f"MINECRAFT {self.version}".strip())
        self.banner.itemconfigure(
            self.banner_sub,
            text=f"{self.current_profile.upper()}   •   {self._ram()} MB   •   {self.mode_var.get().upper()}")
        ms = self.cfg.get("microsoft")
        self.ms_status.configure(
            text=f"✔  Signed in as {ms['name']}" if ms else "Not signed in to Microsoft")
        if self.mode_var.get() == "Microsoft" and ms:
            self.acct_chip.configure(text=f"● {ms['name']}", text_color=ACCENT_HOVER)
        else:
            self.acct_chip.configure(text=f"○ {self.user_var.get() or 'Player'}  (offline)",
                                     text_color=MUTED)

    def _on_mode(self, _=None):
        self.cfg["mode"] = self.mode_var.get()
        save_config(self.cfg)
        self._update_summary()

    # ================= profiles =================
    def _load_profile(self):
        p = self.cfg["profiles"].get(self.current_profile, {})
        self.user_var.set(p.get("username", "Player"))
        self.jvm_var.set(p.get("jvm_args", ""))
        self.ram_var.set(p.get("ram_mb", 4096))
        self.ram_label.configure(text=f"{self._ram()} MB")
        self._set_version(p.get("version", "") or self.version)

    def _save_profile(self):
        self.cfg["profiles"][self.current_profile] = {
            "version": self.version, "ram_mb": self._ram(),
            "username": self.user_var.get().strip() or "Player",
            "jvm_args": self.jvm_var.get().strip()}
        self.cfg["last_profile"] = self.current_profile
        self.cfg["mode"] = self.mode_var.get()
        save_config(self.cfg)

    def _switch_profile(self, name):
        self._save_profile()
        self.current_profile = name
        self._load_profile()
        self._update_summary()

    def _new_profile(self):
        name = ctk.CTkInputDialog(text="Name for the new profile:", title="New profile").get_input()
        name = (name or "").strip()
        if not name or name in self.cfg["profiles"]:
            return
        self._save_profile()
        self.cfg["profiles"][name] = dict(self.cfg["profiles"][self.current_profile])
        self.current_profile = name
        self.profile_menu.configure(values=list(self.cfg["profiles"]))
        self.profile_menu.set(name)
        save_config(self.cfg)
        self._update_summary()

    def _delete_profile(self):
        if len(self.cfg["profiles"]) <= 1:
            return messagebox.showinfo(APP_NAME, "You need at least one profile.")
        del self.cfg["profiles"][self.current_profile]
        self.current_profile = next(iter(self.cfg["profiles"]))
        self.profile_menu.configure(values=list(self.cfg["profiles"]))
        self.profile_menu.set(self.current_profile)
        self._load_profile()
        save_config(self.cfg)
        self._update_summary()

    # ================= versions =================
    def _fetch_versions(self):
        try:
            self.all_versions = mll.utils.get_version_list()
        except Exception as e:
            self.after(0, lambda: self.status.configure(text=f"Could not load versions: {e}"))
            return
        self.after(0, self._versions_ready)

    def _version_ids(self):
        allowed = {"release", "snapshot"} if self.snap_var.get() else {"release"}
        ids = [v["id"] for v in self.all_versions if v["type"] in allowed]
        try:
            for v in reversed(mll.utils.get_installed_versions(str(MC_DIR))):
                if v["id"] not in ids:
                    ids.insert(0, v["id"])
        except Exception:
            pass
        return ids

    def _versions_ready(self):
        ids = self._version_ids()
        if not self.version and ids:
            self._set_version(ids[0])
        self.status.configure(text="Ready")
        self.log(f"Loaded {len(self.all_versions)} versions from Mojang.")

    def _open_picker(self):
        ids = self._version_ids()
        if ids:
            VersionPicker(self, ids, self._set_version)

    def _set_version(self, v):
        self.version = v
        self.version_btn.configure(text=f"{v or 'Select version'}  ▾")
        self._update_summary()

    # ================= Microsoft =================
    def _microsoft_login(self):
        cid = self.cid_entry.get().strip()
        if not cid:
            return messagebox.showinfo(
                APP_NAME,
                "Paste your Azure client ID first.\n\nRegister a free app at portal.azure.com "
                f"(App registrations) with redirect URI:\n{REDIRECT_URI}")
        self.cfg["azure_client_id"] = cid
        save_config(self.cfg)
        try:
            url, state, verifier = mll.microsoft_account.get_secure_login_data(cid, REDIRECT_URI)
        except Exception as e:
            return messagebox.showerror(APP_NAME, str(e))
        webbrowser.open(url)
        redirected = ctk.CTkInputDialog(
            text="Log in in your browser. When you land on a blank page,\n"
                 "copy the full URL from the address bar and paste it here:",
            title="Microsoft login").get_input()
        if not redirected:
            return
        try:
            code = mll.microsoft_account.parse_auth_code_url(redirected.strip(), state)
            data = mll.microsoft_account.complete_login(cid, None, REDIRECT_URI, code, verifier)
        except Exception as e:
            return messagebox.showerror("Login failed", str(e))
        self.cfg["microsoft"] = data
        self.mode_var.set("Microsoft")
        self.cfg["mode"] = "Microsoft"
        save_config(self.cfg)
        self._update_summary()

    def _microsoft_logout(self):
        self.cfg["microsoft"] = None
        self.mode_var.set("Offline")
        self.cfg["mode"] = "Offline"
        save_config(self.cfg)
        self._update_summary()

    def _get_auth(self):
        if self.mode_var.get() == "Microsoft":
            ms = self.cfg.get("microsoft")
            if not ms:
                raise RuntimeError("Log in with Microsoft first, or switch to Offline.")
            try:
                ms = mll.microsoft_account.complete_refresh(
                    self.cfg["azure_client_id"], None, REDIRECT_URI, ms["refresh_token"])
                self.cfg["microsoft"] = ms
                save_config(self.cfg)
            except Exception:
                pass
            return ms["name"], ms["id"], ms["access_token"]
        name = self.user_var.get().strip() or "Player"
        return name, offline_uuid(name), "0"

    # ================= play =================
    def _play(self):
        if self.busy:
            return
        if not self.version:
            return messagebox.showwarning(APP_NAME, "Pick a version first.")
        try:
            auth = self._get_auth()
        except Exception as e:
            return messagebox.showerror(APP_NAME, str(e))
        self._save_profile()
        self.busy = True
        self.play_btn.configure(state="disabled", text="WORKING…")
        threading.Thread(target=self._launch,
                         args=(self.version, auth, self._ram(), self.jvm_var.get().split()),
                         daemon=True).start()

    def _launch(self, version, auth, ram, extra_jvm):
        def set_status(t):
            self.after(0, lambda: self.status.configure(text=t))
            self.log(t)
        def set_max(m): self._max = max(m, 1)
        def set_prog(p): self.after(0, lambda: self.progress.set(min(p / self._max, 1)))
        cb = {"setStatus": lambda t: self.after(0, lambda: self.status.configure(text=t)),
              "setMax": set_max, "setProgress": set_prog}

        try:
            MC_DIR.mkdir(parents=True, exist_ok=True)
            set_status(f"Installing {version}…")
            mll.install.install_minecraft_version(version, str(MC_DIR), callback=cb)

            java = "java"
            try:
                info = mll.runtime.get_version_runtime_information(version, str(MC_DIR))
                if info:
                    set_status("Preparing Java runtime…")
                    mll.runtime.install_jvm_runtime(info["name"], str(MC_DIR), callback=cb)
                    exe = mll.runtime.get_executable_path(info["name"], str(MC_DIR))
                    if exe:
                        java = exe
            except Exception as e:
                self.log(f"Runtime install skipped ({e}); using system Java.")

            username, player_uuid, token = auth
            options = {"username": username, "uuid": player_uuid, "token": token,
                       "jvmArguments": [f"-Xmx{ram}M", f"-Xms{min(ram, 1024)}M"] + extra_jvm,
                       "executablePath": java}
            cmd = mll.command.get_minecraft_command(version, str(MC_DIR), options)
            set_status("Launching…")
            self.after(0, lambda: self.progress.set(1))
            flags = 0x08000000 if os.name == "nt" else 0  # no extra console window
            proc = subprocess.Popen(cmd, cwd=str(MC_DIR), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace",
                                    creationflags=flags)
            set_status("Minecraft is running")
            for line in proc.stdout:
                self.log(line.rstrip())
            proc.wait()
            set_status(f"Game closed (exit code {proc.returncode})")
        except Exception as e:
            err = str(e)
            self.log(f"ERROR: {err}")
            self.after(0, lambda: messagebox.showerror("Launch failed", err))
            self.after(0, lambda: self.status.configure(text="Error"))
        finally:
            self.busy = False
            self.after(0, lambda: (self.play_btn.configure(state="normal", text="PLAY"),
                                   self.progress.set(0)))


if __name__ == "__main__":
    Launcher().mainloop()
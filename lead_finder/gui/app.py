"""Головне вікно: бокове меню, журнал, рядок стану, фонові операції."""

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from lead_finder import paths
from lead_finder.gui import APP_TITLE
from lead_finder.gui.pages.home import HomePage
from lead_finder.gui.pages.letters import LettersPage
from lead_finder.gui.pages.replies import RepliesPage
from lead_finder.gui.pages.search import SearchPage
from lead_finder.gui.pages.settings import SettingsPage
from lead_finder.gui.pages.telegram import TelegramPage
from lead_finder.gui.pages.templates import TemplatesPage
from lead_finder.gui.state import collect_stats
from lead_finder.gui.theme import ERR_TEXT, MUTED, NAV_ACTIVE, NAV_HOVER, OK_TEXT, RED, SIDEBAR, TEXT, WARN_TEXT
from lead_finder.gui.utils import explain_error, missing_settings, save_env
from lead_finder.gui.widgets import Page
from lead_finder.outreach import config


NAV = [("home", "⌂", "Огляд"), ("search", "⌕", "Пошук компаній"), ("letters", "✉", "Листи"),
       ("telegram", "➤", "Telegram"), ("replies", "↩", "Відповіді"),
       ("templates", "✎", "Шаблони"), ("settings", "⚙", "Налаштування")]


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        config.reload()
        ctk.set_appearance_mode(os.getenv("UI_THEME", "dark"))
        self.title(APP_TITLE)
        self.geometry("1260x840")
        self.minsize(1080, 700)

        self.events: queue.Queue = queue.Queue()  # повідомлення з фонових потоків
        self.busy = False
        self.stats: dict = {}
        self._fonts: dict = {}
        self._status_reset = None
        self.current = ""
        bases = paths.list_bases()
        saved = os.getenv("CURRENT_BASE", "")
        if saved not in bases:
            saved = paths.DEFAULT_BASE if paths.DEFAULT_BASE in bases or not bases else bases[0]
        self.base = saved  # з якою базою працюємо (меню ліворуч)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        self.main = ctk.CTkFrame(self, fg_color="transparent")
        self.main.grid(row=0, column=1, sticky="nsew", padx=20, pady=(16, 8))
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(0, weight=1)

        self._build_log()
        self._build_statusbar()

        self.pages: dict[str, Page] = {}
        for key, cls in (("home", HomePage), ("search", SearchPage), ("letters", LettersPage),
                         ("telegram", TelegramPage), ("replies", RepliesPage),
                         ("templates", TemplatesPage), ("settings", SettingsPage)):
            self.pages[key] = cls(self)

        self.bind("<Control-Return>", lambda e: self.shortcut("approve"))
        self.bind("<Alt-Right>", lambda e: self.shortcut("later"))
        self.bind("<Alt-Left>", lambda e: self.shortcut("back"))
        self.bind_all("<Control-KeyPress>", self._clipboard_keys, add=True)
        self.bind_all("<Button-3>", self._context_menu, add=True)
        self._menu = tk.Menu(self, tearoff=0)
        self._menu_target = None
        for label, ev in (("Вирізати", "<<Cut>>"), ("Копіювати", "<<Copy>>"), ("Вставити", "<<Paste>>"),
                          (None, None), ("Виділити все", "<<SelectAll>>")):
            if label is None:
                self._menu.add_separator()
            else:
                self._menu.add_command(label=label, command=lambda ev=ev: self._menu_target.event_generate(ev))

        self.after(100, self._poll)
        self.refresh_all()
        self.show_page("home")

    # --- оформлення ---

    def font(self, size: int = 13, weight: str = "normal", family: str | None = None) -> ctk.CTkFont:
        key = (size, weight, family)
        if key not in self._fonts:
            self._fonts[key] = ctk.CTkFont(size=size, weight=weight, **({"family": family} if family else {}))
        return self._fonts[key]

    def _build_sidebar(self) -> None:
        sb = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color=SIDEBAR)
        sb.grid(row=0, column=0, rowspan=3, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_columnconfigure(0, weight=1)
        sb.grid_rowconfigure(len(NAV) + 3, weight=1)
        ctk.CTkLabel(sb, text="Lead Finder", font=self.font(20, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=20, pady=(22, 0))
        ctk.CTkLabel(sb, text="пошук клієнтів і розсилка", text_color=MUTED, anchor="w").grid(
            row=1, column=0, sticky="ew", padx=20, pady=(0, 12))

        base_box = ctk.CTkFrame(sb, fg_color="transparent")
        base_box.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 12))
        ctk.CTkLabel(base_box, text="База", text_color=MUTED, anchor="w", font=self.font(12)).pack(fill="x")
        self.base_menu = ctk.CTkOptionMenu(base_box, values=[self.base], command=self.set_base, height=32,
                                           dynamic_resizing=False)
        self.base_menu.set(self.base)
        self.base_menu.pack(fill="x")
        self.refresh_bases()

        self.nav_buttons, self.nav_badges = {}, {}
        for i, (key, icon, label) in enumerate(NAV):
            row = i + 3 if key != "settings" else len(NAV) + 4
            b = ctk.CTkButton(sb, text=f"  {icon}   {label}", anchor="w", height=40, corner_radius=8,
                              fg_color="transparent", hover_color=NAV_HOVER, text_color=TEXT,
                              font=self.font(14), command=lambda k=key: self.show_page(k))
            b.grid(row=row, column=0, sticky="ew", padx=10, pady=2)
            badge = ctk.CTkLabel(b, text="", height=20, corner_radius=10, fg_color=("#1f6aa5", "#1f6aa5"),
                                 text_color="white", font=self.font(11, "bold"))
            badge.bind("<Button-1>", lambda e, k=key: self.show_page(k))
            self.nav_buttons[key], self.nav_badges[key] = b, badge

        theme = ctk.CTkSegmentedButton(sb, values=["Темна", "Світла"], command=self.set_theme)
        theme.set("Світла" if ctk.get_appearance_mode() == "Light" else "Темна")
        theme.grid(row=len(NAV) + 5, column=0, sticky="ew", padx=16, pady=(8, 18))

    def _build_log(self) -> None:
        self.log_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.log_frame.grid(row=1, column=1, sticky="ew", padx=20, pady=(0, 6))
        self.log_frame.grid_columnconfigure(0, weight=1)
        self.log_box = ctk.CTkTextbox(self.log_frame, height=170, font=self.font(12, family="Consolas"))
        self.log_box.grid(row=0, column=0, sticky="ew")
        self.log_box.configure(state="disabled")
        self.log_frame.grid_remove()

    def _build_statusbar(self) -> None:
        bar = ctk.CTkFrame(self, height=36, corner_radius=0, fg_color=SIDEBAR)
        bar.grid(row=2, column=1, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(bar, text="Готово", anchor="w", text_color=MUTED)
        self.status.grid(row=0, column=0, sticky="ew", padx=16, pady=6)
        self.progress = ctk.CTkProgressBar(bar, width=200)
        self.progress.grid(row=0, column=1, padx=10)
        self.progress.grid_remove()
        self.log_btn = ctk.CTkButton(bar, text="Журнал ▴", width=100, height=26, fg_color="transparent",
                                     hover_color=NAV_HOVER, text_color=TEXT, command=self.toggle_log)
        self.log_btn.grid(row=0, column=2, padx=8)

    def toggle_log(self, show: bool | None = None) -> None:
        visible = self.log_frame.winfo_ismapped()
        show = (not visible) if show is None else show
        if show:
            self.log_frame.grid()
            self.log_btn.configure(text="Журнал ▾")
        else:
            self.log_frame.grid_remove()
            self.log_btn.configure(text="Журнал ▴")

    # Tk у Windows не розпізнає Ctrl+V/C/X/A при українській чи російській розкладці
    # (приходить keysym «м», а не «v»), тому дивимось на фізичну клавішу.
    CLIPBOARD_KEYCODES = {86: "<<Paste>>", 67: "<<Copy>>", 88: "<<Cut>>", 65: "<<SelectAll>>"}

    def _clipboard_keys(self, event):
        if len(event.keysym) == 1 and event.keysym.isascii():
            return None  # латинська розкладка: Tk впорався сам
        ev = self.CLIPBOARD_KEYCODES.get(event.keycode)
        if ev and isinstance(event.widget, (tk.Entry, tk.Text)):
            event.widget.event_generate(ev)
            return "break"
        return None

    def _context_menu(self, event):
        if isinstance(event.widget, (tk.Entry, tk.Text)):
            self._menu_target = event.widget
            event.widget.focus_set()
            self._menu.tk_popup(event.x_root, event.y_root)

    def set_theme(self, value: str) -> None:
        mode = "light" if value == "Світла" else "dark"
        ctk.set_appearance_mode(mode)
        save_env({"UI_THEME": mode})

    # --- бази ---

    def refresh_bases(self) -> None:
        """Оновлює список баз у меню (після пошуку в нову базу)."""
        bases = paths.list_bases()
        if self.base not in bases:
            bases.append(self.base)  # нова база, в яку ще нічого не знайдено
        self.base_menu.configure(values=sorted(bases, key=str.lower))
        self.base_menu.set(self.base)

    def set_base(self, base: str) -> bool:
        """Перемикає поточну базу. Повертає False, якщо перемкнути зараз не можна."""
        if base == self.base:
            return True
        letters = self.pages.get("letters")
        if letters and letters.sending:
            self.notify("Зачекай, поки завершиться надсилання", "warn")
            self.base_menu.set(self.base)
            return False
        if letters and letters.approved and not messagebox.askyesno(
                APP_TITLE, f"Схвалені листи бази «{self.base}» ({len(letters.approved)}) ще не надіслано.\n"
                           "Перейти до іншої бази? Схвалення скасується."):
            self.base_menu.set(self.base)
            return False
        self.base = base
        save_env({"CURRENT_BASE": base})
        if letters:
            letters.history, letters.approved = [], []
        self.refresh_bases()
        self.refresh_all()
        self.notify(f"Поточна база: {base}")
        return True

    # --- навігація ---

    def show_page(self, key: str) -> None:
        if self.current == key:
            return
        if self.current:
            self.pages[self.current].frame.grid_remove()
            self.nav_buttons[self.current].configure(fg_color="transparent")
        self.current = key
        self.nav_buttons[key].configure(fg_color=NAV_ACTIVE)
        for k, badge in self.nav_badges.items():  # фон під круглими кутами значка
            badge.configure(bg_color=NAV_ACTIVE if k == key else SIDEBAR)
        page = self.pages[key]
        page.frame.grid(row=0, column=0, sticky="nsew")
        page.on_show()

    def shortcut(self, action: str):
        if self.current == "letters":
            self.pages["letters"].shortcut(action)

    def update_badges(self) -> None:
        s = self.stats
        letters = (s.get("followup", 0) + min(s.get("new", 0), self.pages["letters"].remaining_today())
                   if "letters" in self.pages else 0)
        values = {"letters": letters, "telegram": s.get("tg_todo", 0), "replies": s.get("replied_all", 0),
                  "settings": "!" if missing_settings() else ""}
        for key, badge in self.nav_badges.items():
            v = values.get(key, "")
            if v:
                badge.configure(text=f" {v} ", fg_color=RED if v == "!" else ("#1f6aa5", "#1f6aa5"))
                badge.place(relx=1.0, x=-10, rely=0.5, anchor="e")
            else:
                badge.place_forget()

    # --- потоки -> інтерфейс ---

    def post(self, kind: str, payload=None) -> None:
        self.events.put((kind, payload))

    def log(self, text: str) -> None:
        self.post("log", text)

    def notify(self, text: str, level: str = "info") -> None:
        """Коротке повідомлення в рядку стану (і в журналі). Можна викликати з будь-якого потоку."""
        self.post("notify", (text, level))

    def _write_log(self, text: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text.rstrip() + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _show_notice(self, text: str, level: str) -> None:
        color = {"ok": OK_TEXT, "warn": WARN_TEXT, "error": ERR_TEXT}.get(level, TEXT)
        icon = {"ok": "✓ ", "warn": "⚠ ", "error": "✕ "}.get(level, "")
        line = text.splitlines()[0]
        if len(line) > 110:
            line = line[:110].rsplit(" ", 1)[0] + "… (повністю — у журналі)"
        self.status.configure(text=icon + line, text_color=color)
        self._write_log(icon + text)
        if level == "error":
            self.toggle_log(True)
        if self._status_reset:
            self.after_cancel(self._status_reset)
        self._status_reset = self.after(8000, self._reset_status)

    def _reset_status(self) -> None:
        self._status_reset = None
        if not self.busy:
            self.status.configure(text="Готово", text_color=MUTED)

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self._write_log(payload)
                elif kind == "notify":
                    self._show_notice(*payload)
                elif kind == "status":
                    self.status.configure(text=payload, text_color=TEXT)
                elif kind == "progress":
                    if self.progress.cget("mode") != "determinate":
                        self.progress.stop()
                        self.progress.configure(mode="determinate")
                    self.progress.set(payload)
                elif kind == "done":
                    self.busy = False
                    self.progress.stop()
                    self.progress.grid_remove()
                    if not self._status_reset:
                        self.status.configure(text="Готово", text_color=MUTED)
                    self.refresh_all()
                elif kind == "call":
                    payload()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def run_bg(self, title: str, fn) -> bool:
        """Запускає fn у фоновому потоці. Одночасно лише одна довга операція."""
        if self.busy:
            self.notify("Зачекай, попередня операція ще виконується", "warn")
            return False
        self.busy = True
        self.status.configure(text=title + "…", text_color=TEXT)
        self.progress.configure(mode="indeterminate")
        self.progress.grid()
        self.progress.start()
        for page in self.pages.values():
            page.on_busy(True)

        def worker():
            try:
                fn()
            except SystemExit as e:
                self.notify(str(e).lstrip("❌ "), "error")
            except Exception as e:
                self.notify(explain_error(e), "error")
            finally:
                self.post("done")
        threading.Thread(target=worker, daemon=True).start()
        return True

    def run_script(self, args: list[str]) -> int:
        """Запускає python-скрипт і передає його вивід у журнал (викликати з фонового потоку)."""
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.Popen([sys.executable, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", env=env, creationflags=flags,
                             cwd=paths.ROOT)
        for line in p.stdout:
            self.log(line)
        return p.wait()

    def refresh_all(self) -> None:
        tg = self.pages["telegram"].per_day() if "telegram" in self.pages else 5
        self.stats = collect_stats(self.base, tg)
        for page in self.pages.values():
            if not self.busy:
                page.on_busy(False)
            page.refresh()
        self.update_badges()

    def guarded(self, fn, *args):
        """Виконує дію інтерфейсу; помилку показує в рядку стану замість traceback у консолі."""
        try:
            return fn(*args)
        except Exception as e:
            self.notify(str(e), "error")


def main() -> None:
    App().mainloop()

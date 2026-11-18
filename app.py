"""
Lead Finder & Outreach — графічний інтерфейс (CustomTkinter).

    python app.py

Розділи (бокове меню):
  Огляд         — що зробити сьогодні, воронка
  Пошук         — знайти компанії через Google Places API і зібрати контакти з їхніх сайтів
  Листи         — переглянути, відредагувати й надіслати персональні листи та нагадування
  Telegram      — кому написати вручну сьогодні, з готовим текстом
  Відповіді     — перевірити вхідні, хто відповів
  Налаштування  — ключі та пошта (.env)
"""

import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import webbrowser
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
import tkinter as tk
from tkinter import messagebox
from urllib.parse import quote

os.chdir(Path(__file__).resolve().parent)  # .env, leads.csv і черга лежать поруч зі скриптом

import customtkinter as ctk
from dotenv import dotenv_values, load_dotenv

import outreach as O

APP_TITLE = "Lead Finder & Outreach"
ENV_FILE = Path(".env")

DEFAULT_QUERIES = ["маркетингова агенція", "digital агенція", "рекламна агенція",
                   "SMM агенція", "агенція контекстної реклами"]
DEFAULT_CITIES = ["Київ", "Львів", "Харків", "Одеса", "Дніпро", "Запоріжжя", "Вінниця",
                  "Івано-Франківськ", "Тернопіль", "Луцьк", "Рівне", "Хмельницький", "Житомир",
                  "Чернівці", "Ужгород", "Полтава", "Черкаси", "Чернігів", "Суми", "Миколаїв"]

# (заголовок, пояснення, [(ключ, підпис, секрет, підказка)])
SETTINGS = [
    ("Пошук компаній", "Потрібно для розділу «Пошук».", [
        ("GOOGLE_PLACES_KEY", "Google Places API key", True,
         "console.cloud.google.com → APIs & Services → увімкни «Places API (New)» → Credentials → Create API key"),
    ]),
    ("Пошта", "З цієї адреси йдуть листи, і тут програма шукає відповіді.", [
        ("EMAIL_USER", "Gmail-адреса", False, "Наприклад: name@gmail.com"),
        ("EMAIL_PASS", "Пароль застосунку", True,
         "Не звичайний пароль! myaccount.google.com → Безпека → Двоетапна перевірка → Паролі застосунків"),
    ]),
    ("Підпис", "Підставляється в кожен лист і Telegram-повідомлення.", [
        ("SENDER_NAME", "Ім'я", False, ""),
        ("SENDER_TG", "Твій Telegram", False, "Наприклад: @username"),
        ("PORTFOLIO", "Портфоліо", False, "Посилання, яке побачить агенція"),
    ]),
    ("Надсилання", "Випадкова пауза між листами, щоб пошта не потрапила в спам.", [
        ("DELAY_MIN", "Пауза від, секунд", False, "За замовчуванням 60"),
        ("DELAY_MAX", "Пауза до, секунд", False, "За замовчуванням 180"),
    ]),
    ("Звіти в Telegram (необов'язково)", "Лише для щоденного запуску з термінала (run.sh).", [
        ("TG_BOT_TOKEN", "Токен бота", True, ""),
        ("TG_CHAT_ID", "Chat ID", False, ""),
    ]),
    ("Сервери пошти", "Для Gmail нічого міняти не треба.", [
        ("SMTP_HOST", "SMTP сервер", False, "smtp.gmail.com"),
        ("SMTP_PORT", "SMTP порт", False, "465"),
        ("IMAP_HOST", "IMAP сервер", False, "imap.gmail.com"),
    ]),
]
REQUIRED = {"GOOGLE_PLACES_KEY": "Google Places API key", "EMAIL_USER": "Gmail-адреса",
            "EMAIL_PASS": "пароль застосунку Gmail"}

# ---------- кольори (світла тема, темна тема) ----------
MUTED = ("gray40", "gray62")
CARD = ("gray95", "gray17")
CARD_2 = ("gray88", "gray22")
SIDEBAR = ("gray90", "gray13")
NAV_ACTIVE = ("gray80", "gray25")
NAV_HOVER = ("gray84", "gray20")
TEXT = ("gray10", "gray92")
SECONDARY = ("gray78", "gray28")
SECONDARY_HOVER = ("gray70", "gray34")
GREEN, GREEN_HOVER = ("#2e7d32", "#2e7d32"), ("#1b5e20", "#1b5e20")
RED, RED_HOVER = ("#c62828", "#8e2b2b"), ("#a51f1f", "#6d1f1f")
OK_TEXT = ("#2e7d32", "#66bb6a")
WARN_TEXT = ("#b26a00", "#ffb74d")
ERR_TEXT = ("#c62828", "#ef5350")
ACCENT_TEXT = ("#1f6aa5", "#5aa9e6")

QUEUE_LOCK = threading.Lock()  # черга пишеться з інтерфейсу і з потоку надсилання


# ---------- конфіг ----------

def reload_config() -> None:
    """Перечитує .env і оновлює налаштування в модулі outreach."""
    load_dotenv(ENV_FILE, override=True)
    def g(key: str, default: str = "") -> str:  # порожнє поле в .env = значення за замовчуванням
        return os.getenv(key) or default
    O.EMAIL_USER, O.EMAIL_PASS = g("EMAIL_USER", ""), g("EMAIL_PASS", "")
    O.SMTP_HOST, O.SMTP_PORT = g("SMTP_HOST", "smtp.gmail.com"), int(g("SMTP_PORT", "465") or 465)
    O.SMTP_SSL = g("SMTP_SSL", "1") == "1"
    O.IMAP_HOST = g("IMAP_HOST", "imap.gmail.com")
    O.SENDER_NAME, O.SENDER_TG = g("SENDER_NAME", O.SENDER_NAME), g("SENDER_TG", O.SENDER_TG)
    O.PORTFOLIO = g("PORTFOLIO", O.PORTFOLIO)
    O.TG_BOT_TOKEN, O.TG_CHAT_ID = g("TG_BOT_TOKEN", ""), g("TG_CHAT_ID", "")
    O.DELAY_MIN, O.DELAY_MAX = int(g("DELAY_MIN", "60") or 60), int(g("DELAY_MAX", "180") or 180)


def save_env(values: dict) -> None:
    """Оновлює .env, зберігаючи ключі, яких немає у формі."""
    current = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    current.update(values)
    for k, v in values.items():
        if v is None:
            os.environ.pop(k, None)  # load_dotenv не прибирає видалені ключі
    lines = [f"{k}={v}" for k, v in current.items() if v is not None]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def explain_error(e: Exception) -> str:
    """Перекладає типові помилки пошти на зрозумілу мову."""
    text = str(e)
    auth_failed = (isinstance(e, O.smtplib.SMTPAuthenticationError)
                   or (isinstance(e, O.imaplib.IMAP4.error) and "AUTHENTICATIONFAILED" in text)
                   # Gmail просто обриває з'єднання на логіні, якщо пароль не підходить
                   or (isinstance(e, O.smtplib.SMTPServerDisconnected) and "unexpectedly closed" in text))
    if auth_failed:
        return ("Схоже, Gmail не прийняв адресу або пароль. Потрібен пароль застосунку (16 літер), "
                "а не звичайний пароль від пошти: myaccount.google.com → Безпека → Двоетапна перевірка → "
                "Паролі застосунків. Створи новий і встав його в «Налаштуваннях».")
    if isinstance(e, (OSError, TimeoutError)) and not isinstance(e, O.smtplib.SMTPException):
        return f"Немає з'єднання з сервером пошти. Перевір інтернет і адреси серверів. ({type(e).__name__}: {e})"
    return f"{type(e).__name__}: {e}"


def missing_settings() -> list[str]:
    return [label for key, label in REQUIRED.items() if not os.getenv(key)]


# ---------- дані ----------

def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def row_key(r: dict) -> tuple:
    return (r.get("name") or "").lower(), r.get("website") or ""


def read_queue() -> list[dict]:
    rows = O.read_csv(O.QUEUE)
    O.ensure_priority(rows)
    return rows


def save_row(r: dict, **fields) -> None:
    """Оновлює один рядок черги у файлі, не чіпаючи решту.

    Перечитує файл перед записом, тож зміни з інших розділів (і з потоку надсилання) не губляться.
    """
    r.update(fields)
    with QUEUE_LOCK:
        fresh = O.read_csv(O.QUEUE)
        key = row_key(r)
        for f in fresh:
            if row_key(f) == key:
                f.update({k: r.get(k, "") for k in O.FIELDS})
                break
        else:
            fresh.append(r)
        try:
            O.write_queue(fresh)
        except PermissionError:
            raise RuntimeError(f"Не вдалося зберегти {O.QUEUE}: файл відкритий в іншій програмі "
                               f"(Excel?). Закрий його і повтори.") from None


def wants_send(r: dict) -> bool:
    return (r.get("send") or "yes").strip().lower() == "yes"


def new_letter_candidates(rows: list[dict]) -> list[dict]:
    # Компанії з Telegram — в кінець: їм краще написати в Telegram, а листи спершу тим,
    # з ким інакше не зв'язатись. Одна компанія — один канал.
    pool = [r for r in rows if r.get("status") == "pending" and wants_send(r) and r.get("email")]
    return sorted(pool, key=lambda r: (bool(r.get("telegram")), -int(r.get("priority") or 0)))


def followup_candidates(rows: list[dict]) -> list[dict]:
    cutoff = datetime.now() - timedelta(days=O.FOLLOWUP_DAYS)
    out = []
    for r in rows:
        if r.get("status") != "sent" or r.get("followup_at") or not r.get("sent_at") or not r.get("message_id"):
            continue
        try:
            if datetime.fromisoformat(r["sent_at"]) <= cutoff:
                out.append(r)
        except ValueError:
            pass
    return out


def tg_done_today(rows: list[dict]) -> list[dict]:
    return [r for r in rows if (r.get("tg_status") or "") == f"sent {today_str()}"]


def tg_pool(rows: list[dict]) -> list[dict]:
    return O.by_priority([r for r in rows if r.get("telegram") and r.get("status") == "pending" and wants_send(r)])


def sent_today(rows: list[dict]) -> int:
    return sum(1 for r in rows if (r.get("sent_at") or "").startswith(today_str()))


def collect_stats(tg_per_day: int) -> dict:
    leads = O.read_csv(O.LEADS)
    rows = read_queue()
    known = {r["email"].lower() for r in rows if r.get("email")} | {(r.get("name") or "").lower() for r in rows}
    unprepared = 0
    for l in leads:
        if l.get("status") != "ok":
            continue
        em = O.pick_email(l.get("emails", ""))
        if not (em or l.get("telegram")):
            continue
        if (em and em.lower() in known) or (l.get("name") or "").lower() in known:
            continue
        unprepared += 1
    lst = Counter(l.get("status", "") for l in leads)
    done_tg = len(tg_done_today(rows))
    return {
        "leads": len(leads),
        "leads_email": sum(1 for l in leads if l.get("emails")),
        "leads_tg": sum(1 for l in leads if l.get("telegram")),
        "leads_no_contacts": lst.get("no contacts", 0),
        "leads_unreachable": lst.get("site unreachable", 0),
        "unprepared": unprepared,
        "queue": len(rows),
        "status": Counter(r.get("status") for r in rows),
        "new": len(new_letter_candidates(rows)),
        "followup": len(followup_candidates(rows)),
        "sent_today": sent_today(rows),
        "tg_done_today": done_tg,
        "tg_todo": min(len(tg_pool(rows)), max(0, tg_per_day - done_tg)),
        "tg_pool": len(tg_pool(rows)),
    }


def int_of(entry, default: int) -> int:
    try:
        return max(0, int(entry.get()))
    except ValueError:
        return default


def plural(n: int, one: str, few: str, many: str) -> str:
    """plural(3, 'лист', 'листи', 'листів') -> '3 листи'"""
    if n % 10 == 1 and n % 100 != 11:
        w = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = few
    else:
        w = many
    return f"{n} {w}"


# ---------- головне вікно ----------

NAV = [("home", "⌂", "Огляд"), ("search", "⌕", "Пошук компаній"), ("letters", "✉", "Листи"),
       ("telegram", "➤", "Telegram"), ("replies", "↩", "Відповіді"),
       ("templates", "✎", "Шаблони"), ("settings", "⚙", "Налаштування")]


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        reload_config()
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
        sb.grid_rowconfigure(len(NAV) + 2, weight=1)
        ctk.CTkLabel(sb, text="Lead Finder", font=self.font(20, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=20, pady=(22, 0))
        ctk.CTkLabel(sb, text="пошук клієнтів і розсилка", text_color=MUTED, anchor="w").grid(
            row=1, column=0, sticky="ew", padx=20, pady=(0, 18))

        self.nav_buttons, self.nav_badges = {}, {}
        for i, (key, icon, label) in enumerate(NAV):
            row = i + 2 if key != "settings" else len(NAV) + 3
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
        theme.grid(row=len(NAV) + 4, column=0, sticky="ew", padx=16, pady=(8, 18))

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
        st = s.get("status", Counter())
        letters = (s.get("followup", 0) + min(s.get("new", 0), self.pages["letters"].remaining_today())
                   if "letters" in self.pages else 0)
        values = {"letters": letters, "telegram": s.get("tg_todo", 0), "replies": st.get("replied", 0),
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
                             text=True, encoding="utf-8", errors="replace", env=env, creationflags=flags)
        for line in p.stdout:
            self.log(line)
        return p.wait()

    def refresh_all(self) -> None:
        tg = self.pages["telegram"].per_day() if "telegram" in self.pages else 5
        self.stats = collect_stats(tg)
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


# ---------- базові віджети ----------

class Page:
    title = ""
    subtitle = ""

    def __init__(self, app: App):
        self.app = app
        self.frame = ctk.CTkFrame(app.main, fg_color="transparent")
        self.frame.grid_columnconfigure(0, weight=1)
        self.frame.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(self.frame, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text=self.title, font=app.font(24, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(head, text=self.subtitle, text_color=MUTED, anchor="w", justify="left").grid(
            row=1, column=0, sticky="w")
        self.actions = ctk.CTkFrame(head, fg_color="transparent", height=1)
        self.actions.grid(row=0, column=1, rowspan=2, sticky="e")
        self.body = ctk.CTkFrame(self.frame, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.build(self.body)

    def build(self, body) -> None:
        pass

    def refresh(self) -> None:
        pass

    def on_show(self) -> None:
        self.refresh()

    def on_busy(self, busy: bool) -> None:
        pass


def button(parent, text: str, command, kind: str = "primary", **kw) -> ctk.CTkButton:
    style = {
        "primary": {},
        "secondary": {"fg_color": SECONDARY, "hover_color": SECONDARY_HOVER, "text_color": TEXT},
        "ghost": {"fg_color": "transparent", "hover_color": NAV_HOVER, "text_color": ACCENT_TEXT},
        "success": {"fg_color": GREEN, "hover_color": GREEN_HOVER},
        "danger": {"fg_color": "transparent", "hover_color": NAV_HOVER, "text_color": ERR_TEXT,
                   "border_width": 1, "border_color": ERR_TEXT},
    }[kind]
    kw.setdefault("height", 34)
    return ctk.CTkButton(parent, text=text, command=command, corner_radius=8, **style, **kw)


def card(parent, **kw) -> ctk.CTkFrame:
    return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12, **kw)


def tiles(parent, items: list[tuple[str, object, str]], app: App) -> None:
    """Ряд плиток з числами: (підпис, значення, пояснення)."""
    for w in parent.winfo_children():
        w.destroy()
    for i, (label, value, hint) in enumerate(items):
        parent.grid_columnconfigure(i, weight=1, uniform="tile")
        t = card(parent)
        t.grid(row=0, column=i, padx=(0 if i == 0 else 8, 0), sticky="nsew")
        ctk.CTkLabel(t, text=str(value), font=app.font(26, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(t, text=label, anchor="w", font=app.font(13, "bold")).pack(fill="x", padx=14)
        ctk.CTkLabel(t, text=hint, anchor="w", text_color=MUTED, font=app.font(11), justify="left",
                     wraplength=125).pack(fill="x", padx=14, pady=(0, 12))


# ---------- Огляд ----------

class HomePage(Page):
    title = "Огляд"
    subtitle = "Що зробити сьогодні. Виконуй кроки згори вниз."

    def build(self, body) -> None:
        body.grid_columnconfigure(0, weight=1)
        self.setup = card(body, border_width=1, border_color=WARN_TEXT)
        self.setup.grid_columnconfigure(0, weight=1)
        self.setup_text = ctk.CTkLabel(self.setup, text="", anchor="w", justify="left", text_color=WARN_TEXT,
                                       font=self.app.font(13, "bold"))
        self.setup_text.grid(row=0, column=0, sticky="ew", padx=16, pady=14)
        button(self.setup, "Відкрити налаштування", lambda: self.app.show_page("settings")).grid(
            row=0, column=1, padx=16)

        ctk.CTkLabel(body, text="Сьогодні", font=self.app.font(16, "bold"), anchor="w").grid(
            row=1, column=0, sticky="ew", pady=(4, 6))
        self.tasks = card(body)
        self.tasks.grid(row=2, column=0, sticky="ew")
        self.tasks.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(body, text="Воронка", font=self.app.font(16, "bold"), anchor="w").grid(
            row=3, column=0, sticky="ew", pady=(20, 6))
        self.funnel = ctk.CTkFrame(body, fg_color="transparent")
        self.funnel.grid(row=4, column=0, sticky="ew")

    def refresh(self) -> None:
        s, app = self.app.stats, self.app
        miss = missing_settings()
        if miss:
            self.setup_text.configure(text="Щоб почати, заповни в налаштуваннях: " + ", ".join(miss))
            self.setup.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        else:
            self.setup.grid_remove()

        st = s["status"]
        letters: LettersPage = app.pages["letters"]
        remaining = letters.remaining_today()
        tasks = []  # (зроблено?, заголовок, пояснення, кнопка, дія)
        waiting = st.get("sent", 0) + st.get("followed_up", 0)
        if waiting:
            tasks.append((False, "Перевірити відповіді",
                          f"{plural(waiting, 'компанія чекає', 'компанії чекають', 'компаній чекають')} на відповідь. "
                          "Подивись, чи хтось відписав.",
                          "Перевірити пошту", app.pages["replies"].check))
        if s["followup"]:
            tasks.append((False, "Надіслати нагадування",
                          f"{plural(s['followup'], 'компанія мовчить', 'компанії мовчать', 'компаній мовчать')} "
                          f"{O.FOLLOWUP_DAYS}+ дні після листа.",
                          "Переглянути", lambda: letters.open_mode(followup=True)))
        if s["new"] and remaining:
            tasks.append((False, "Надіслати нові листи",
                          f"Сьогодні надіслано {s['sent_today']} з {letters.limit()}. "
                          f"У черзі {plural(s['new'], 'лист', 'листи', 'листів')}.",
                          "Переглянути листи", lambda: letters.open_mode(followup=False)))
        elif s["new"]:
            tasks.append((True, "Нові листи",
                          f"Денний ліміт виконано: сьогодні надіслано {s['sent_today']}. Продовжиш завтра.",
                          None, None))
        if s["tg_todo"]:
            tasks.append((False, "Написати в Telegram",
                          f"{plural(s['tg_todo'], 'компанія', 'компанії', 'компаній')} на сьогодні, текст уже готовий.",
                          "Відкрити список", lambda: app.show_page("telegram")))
        elif s["tg_done_today"]:
            tasks.append((True, "Telegram", f"Сьогодні написано {s['tg_done_today']}. На сьогодні все.", None, None))
        if s["unprepared"]:
            tasks.append((False, "Скласти листи для нових компаній",
                          f"У базі {plural(s['unprepared'], 'нова компанія', 'нові компанії', 'нових компаній')} "
                          "без листа. Програма напише персональні листи (кілька хвилин).",
                          "Скласти листи", letters.prepare))
        if not s["new"] and not s["unprepared"] and not s["tg_pool"]:
            tasks.append((False, "Знайти нові компанії",
                          "Черга порожня: усім, кого знайшли, вже написали." if s["leads"] else
                          "База ще порожня. Почни з пошуку агенцій у потрібних містах.",
                          "До пошуку", lambda: app.show_page("search")))
        if not any(not t[0] for t in tasks):
            tasks.append((True, "На сьогодні все зроблено", "Можна повертатися завтра.", None, None))

        for w in self.tasks.winfo_children():
            w.destroy()
        for i, (done, title, text, btn, action) in enumerate(tasks):
            pad = (14 if i == 0 else 6, 14 if i == len(tasks) - 1 else 6)
            ctk.CTkLabel(self.tasks, text="✓" if done else str(sum(1 for t in tasks[:i + 1] if not t[0])),
                         width=30, height=30, corner_radius=15, font=app.font(13, "bold"),
                         fg_color=GREEN if done else ("#1f6aa5", "#1f6aa5"), text_color="white").grid(
                row=i, column=0, padx=(16, 12), pady=pad)
            box = ctk.CTkFrame(self.tasks, fg_color="transparent")
            box.grid(row=i, column=1, sticky="ew", pady=pad)
            ctk.CTkLabel(box, text=title, anchor="w", font=app.font(14, "bold"),
                         text_color=MUTED if done else TEXT).pack(fill="x")
            ctk.CTkLabel(box, text=text, anchor="w", justify="left", text_color=MUTED).pack(fill="x")
            if btn:
                button(self.tasks, btn, action, width=170).grid(row=i, column=2, padx=16, pady=pad)

        contacted = sum(st.get(k, 0) for k in ("sent", "followed_up", "replied", "telegram", "bounced"))
        emailed = st.get("sent", 0) + st.get("followed_up", 0) + st.get("replied", 0)
        rate = f"{st.get('replied', 0) / emailed:.0%}" if emailed else "—"
        tiles(self.funnel, [
            ("У базі", s["leads"], "знайдено пошуком"),
            ("Готові листи", st.get("pending", 0), "ще не надіслані"),
            ("Зв'язались", contacted, "лист або Telegram"),
            ("Нагадали", st.get("followed_up", 0), "надіслано нагадування"),
            ("Відповіли", st.get("replied", 0), "чекають на тебе"),
            ("Конверсія", rate, "відповідей на листи"),
        ], app)


# ---------- Пошук ----------

class SearchPage(Page):
    title = "Пошук компаній"
    subtitle = "Знаходить компанії в Google Maps і збирає з їхніх сайтів email, телефон і соцмережі."

    def build(self, body) -> None:
        app = self.app
        self.stop_flag = threading.Event()
        body.grid_columnconfigure((0, 1), weight=1, uniform="col")
        body.grid_rowconfigure(1, weight=1)

        def column(col: int, title: str, hint: str, default: list[str]):
            c = card(body)
            c.grid(row=1, column=col, sticky="nsew", padx=(0 if col == 0 else 8, 0))
            c.grid_columnconfigure(0, weight=1)
            c.grid_rowconfigure(2, weight=1)
            head = ctk.CTkFrame(c, fg_color="transparent")
            head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 0))
            ctk.CTkLabel(head, text=title, font=app.font(15, "bold")).pack(side="left")
            count = ctk.CTkLabel(head, text="", text_color=MUTED)
            count.pack(side="left", padx=8)
            ctk.CTkLabel(c, text=hint, text_color=MUTED, anchor="w").grid(row=1, column=0, sticky="ew", padx=14)
            box = ctk.CTkTextbox(c, font=app.font(13), fg_color=CARD_2)
            box.grid(row=2, column=0, sticky="nsew", padx=14, pady=8)
            box.insert("1.0", "\n".join(default))
            box.bind("<KeyRelease>", lambda _e: self.update_estimate())
            links = ctk.CTkFrame(c, fg_color="transparent")
            links.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))

            def reset():
                box.delete("1.0", "end")
                box.insert("1.0", "\n".join(default))
                self.update_estimate()

            def clear():
                box.delete("1.0", "end")
                self.update_estimate()
            button(links, "Як було", reset, "ghost", width=80, height=26).pack(side="left")
            button(links, "Очистити", clear, "ghost", width=80, height=26).pack(side="left")
            return box, count

        self.queries, self.q_count = column(0, "Що шукати", "Кожен запит з нового рядка", DEFAULT_QUERIES)
        self.cities, self.c_count = column(1, "Де шукати", "Кожне місто з нового рядка", DEFAULT_CITIES)

        bottom = card(body)
        bottom.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        bottom.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(bottom, text="Компаній на запит:").grid(row=0, column=0, padx=(16, 8), pady=(14, 4))
        self.max_var = ctk.StringVar(value="20")
        ctk.CTkSegmentedButton(bottom, values=["20", "40", "60"], variable=self.max_var,
                               command=lambda _: self.update_estimate()).grid(row=0, column=1, pady=(14, 4))
        self.estimate = ctk.CTkLabel(bottom, text="", text_color=MUTED, anchor="w", justify="left")
        self.estimate.grid(row=0, column=2, sticky="ew", padx=16, pady=(14, 4))
        self.stop_btn = button(bottom, "Зупинити", self.stop_flag.set, "secondary", width=110)
        self.search_btn = button(bottom, "Знайти компанії", self.start, width=170, height=38,
                                 font=app.font(14, "bold"))
        self.search_btn.grid(row=0, column=4, padx=16, pady=(14, 4))
        self.auto_prepare = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(bottom, text="Після пошуку одразу скласти листи для нових компаній",
                        variable=self.auto_prepare).grid(row=1, column=0, columnspan=3, sticky="w",
                                                         padx=16, pady=(4, 14))

        ctk.CTkLabel(body, text="База компаній", font=app.font(16, "bold"), anchor="w").grid(
            row=3, column=0, sticky="w", pady=(18, 6))
        button(body, "Відкрити таблицю", lambda: open_file(O.LEADS), "ghost", width=140).grid(
            row=3, column=1, sticky="e", pady=(18, 6))
        self.base = ctk.CTkFrame(body, fg_color="transparent")
        self.base.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.update_estimate()

    def _lines(self, box) -> list[str]:
        return [l.strip() for l in box.get("1.0", "end").splitlines() if l.strip()]

    def update_estimate(self) -> None:
        q, c = self._lines(self.queries), self._lines(self.cities)
        self.q_count.configure(text=plural(len(q), "запит", "запити", "запитів"))
        self.c_count.configure(text=plural(len(c), "місто", "міста", "міст"))
        n = len(q) * len(c)
        pages = (int(self.max_var.get()) + 19) // 20
        self.estimate.configure(
            text=f"{plural(n, 'пошук', 'пошуки', 'пошуків')} ({len(q)} × {len(c)}), "
                 f"до {n * int(self.max_var.get())} компаній, до {n * pages} звернень до Google API.\n"
                 "Компанії, які вже є в базі, пропускаються.")

    def refresh(self) -> None:
        s = self.app.stats
        tiles(self.base, [
            ("Усього", s["leads"], "компаній у базі"),
            ("З email", s["leads_email"], "можна надіслати лист"),
            ("З Telegram", s["leads_tg"], "можна написати вручну"),
            ("Без контактів", s["leads_no_contacts"], "на сайті нічого не знайшли"),
            ("Сайт не відкрився", s["leads_unreachable"], "недоступний під час пошуку"),
        ], self.app)

    def on_busy(self, busy: bool) -> None:
        self.search_btn.configure(state="disabled" if busy else "normal")

    def start(self) -> None:
        if not os.getenv("GOOGLE_PLACES_KEY"):
            self.app.notify("Спершу додай Google Places API key у «Налаштуваннях»", "warn")
            self.app.show_page("settings")
            return
        queries, cities, mx = self._lines(self.queries), self._lines(self.cities), self.max_var.get()
        if not queries or not cities:
            self.app.notify("Додай хоча б один запит і одне місто", "warn")
            return
        auto = self.auto_prepare.get()
        self.stop_flag.clear()

        def job():
            total = len(cities)
            for i, city in enumerate(cities, 1):
                if self.stop_flag.is_set():
                    self.app.notify(f"Пошук зупинено після {i - 1} з {total} міст", "warn")
                    break
                self.app.post("status", f"Пошук: {city} ({i}/{total})")
                self.app.post("progress", (i - 1) / total)
                args = ["leads.py", "-o", str(O.LEADS), "--max", mx]
                for q in queries:
                    args += ["-q", f"{q} {city}"]
                self.app.run_script(args)
            else:
                self.app.post("progress", 1)
                self.app.notify("Пошук завершено", "ok")
            if auto and not self.stop_flag.is_set():
                self.app.post("status", "Складаю листи для нових компаній…")
                self.app.run_script(["outreach.py", "prepare"])
                self.app.notify("Пошук завершено, листи складено. Далі: розділ «Листи»", "ok")
            self.app.post("call", lambda: self.stop_btn.grid_remove())

        if self.app.run_bg("Пошук компаній", job):
            self.stop_btn.grid(row=0, column=3, pady=(14, 4))


# ---------- Листи ----------

class LettersPage(Page):
    title = "Листи"
    subtitle = "Перевір кожен лист, за потреби виправ і схвали. Схвалені листи надсилаються з паузами."

    def build(self, body) -> None:
        app = self.app
        self.queue_rows: list[dict] = []
        self.candidates: list[dict] = []
        self.idx = 0
        self.approved: list[dict] = []
        self.history: list[tuple] = []
        self.sending = False
        self.stop_flag = threading.Event()

        button(self.actions, "Скласти листи з бази", self.prepare, "secondary", width=180).pack(side="right")

        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        # --- панель режиму ---
        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.mode = ctk.CTkSegmentedButton(bar, values=["Нові листи", "Нагадування"], command=self.change_mode,
                                           font=app.font(13, "bold"), height=34)
        self.mode.set("Нові листи")
        self.mode.pack(side="left")
        self.mode_value = "Нові листи"
        self.position = ctk.CTkLabel(bar, text="", text_color=MUTED)
        self.position.pack(side="left", padx=16)
        self.limit_entry = ctk.CTkEntry(bar, width=50, justify="center")
        self.limit_entry.insert(0, os.getenv("DAILY_LIMIT") or "10")
        self.limit_entry.pack(side="right")
        self.limit_entry.bind("<FocusOut>", lambda e: self.limit_changed())
        self.limit_entry.bind("<Return>", lambda e: self.limit_changed())
        ctk.CTkLabel(bar, text="Листів на день:").pack(side="right", padx=8)

        # --- картка листа ---
        self.card = card(body)
        self.card.grid(row=1, column=0, sticky="nsew")
        self.card.grid_columnconfigure(1, weight=1)
        self.card.grid_rowconfigure(4, weight=1)
        self.company = ctk.CTkLabel(self.card, text="", anchor="w", font=app.font(20, "bold"))
        self.company.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(14, 0))
        self.site_btn = button(self.card, "Відкрити сайт ↗", self.open_site, "ghost", width=130)
        self.site_btn.grid(row=0, column=2, padx=12, pady=(14, 0))
        self.meta = ctk.CTkLabel(self.card, text="", anchor="w", text_color=MUTED, justify="left")
        self.meta.grid(row=1, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 10))
        ctk.CTkLabel(self.card, text="Кому", text_color=MUTED).grid(row=2, column=0, sticky="w", padx=(16, 8), pady=3)
        self.to = ctk.CTkEntry(self.card, fg_color=CARD_2)
        self.to.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(0, 16), pady=3)
        ctk.CTkLabel(self.card, text="Тема", text_color=MUTED).grid(row=3, column=0, sticky="w", padx=(16, 8), pady=3)
        self.subject = ctk.CTkEntry(self.card, fg_color=CARD_2)
        self.subject.grid(row=3, column=1, columnspan=2, sticky="ew", padx=(0, 16), pady=3)
        self.body_box = ctk.CTkTextbox(self.card, wrap="word", font=app.font(14), fg_color=CARD_2)
        self.body_box.grid(row=4, column=0, columnspan=3, sticky="nsew", padx=16, pady=(8, 10))
        for w in (self.body_box, self.to, self.subject):  # щоб Ctrl+Enter не вставляв новий рядок
            w.bind("<Control-Return>", lambda e: (self.shortcut("approve"), "break")[1])

        acts = ctk.CTkFrame(self.card, fg_color="transparent")
        acts.grid(row=5, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 6))
        self.back_btn = button(acts, "← Назад", self.back, "secondary", width=90)
        self.back_btn.pack(side="left")
        self.skip_btn = button(acts, "Не писати цій компанії", self.skip, "danger", width=180)
        self.skip_btn.pack(side="left", padx=8)
        self.approve_btn = button(acts, "✓  Схвалити", self.approve, "success", width=150, height=38,
                                  font=app.font(14, "bold"))
        self.approve_btn.pack(side="right")
        self.later_btn = button(acts, "Пізніше →", self.later, "secondary", width=110)
        self.later_btn.pack(side="right", padx=8)
        ctk.CTkLabel(self.card, text="«Пізніше» — лист лишається в черзі.  «Не писати» — компанія зникає з черги назавжди.\n"
                                     "Клавіші: Ctrl+Enter — схвалити,  Alt+→ — пізніше,  Alt+← — назад.",
                     justify="left",
                     text_color=MUTED, font=app.font(11), anchor="w").grid(
            row=6, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 12))

        # --- порожній стан (замість картки) ---
        self.empty = card(body)
        self.empty.grid(row=1, column=0, sticky="nsew")
        self.empty.grid_columnconfigure(0, weight=1)
        self.empty.grid_rowconfigure((0, 4), weight=1)
        self.empty_title = ctk.CTkLabel(self.empty, text="", font=app.font(18, "bold"))
        self.empty_title.grid(row=1, column=0, padx=24)
        self.empty_text = ctk.CTkLabel(self.empty, text="", text_color=MUTED, justify="center", wraplength=520)
        self.empty_text.grid(row=2, column=0, padx=24, pady=(6, 14))
        self.empty_btn = button(self.empty, "", None, width=200)
        self.empty_btn.grid(row=3, column=0)

        # --- схвалені ---
        side = card(body, width=290)
        side.grid(row=1, column=1, sticky="nsew", padx=(12, 0))
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(side, text="До відправки", font=app.font(15, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=14, pady=(14, 0))
        self.side_info = ctk.CTkLabel(side, text="", text_color=MUTED, anchor="w", justify="left", wraplength=260)
        self.side_info.grid(row=1, column=0, sticky="ew", padx=14)
        self.approved_list = ctk.CTkScrollableFrame(side, fg_color="transparent")
        self.approved_list.grid(row=2, column=0, sticky="nsew", padx=6, pady=6)
        self.approved_list.grid_columnconfigure(0, weight=1)
        self.send_btn = button(side, "Надіслати", self.send, height=40, font=app.font(14, "bold"))
        self.send_btn.grid(row=3, column=0, sticky="ew", padx=14)
        self.send_hint = ctk.CTkLabel(side, text="", text_color=MUTED, font=app.font(11), wraplength=260,
                                      justify="left", anchor="w")
        self.send_hint.grid(row=4, column=0, sticky="ew", padx=14, pady=(4, 0))
        self.stop_btn = button(side, "Зупинити надсилання", self.stop_flag.set, "secondary")
        self.stop_btn.grid(row=5, column=0, sticky="ew", padx=14, pady=(6, 0))
        self.stop_btn.grid_remove()
        ctk.CTkLabel(side, text="", height=6).grid(row=6, column=0)

    # --- стан ---

    def is_followup(self) -> bool:
        return self.mode_value == "Нагадування"

    def limit(self) -> int:
        return int_of(self.limit_entry, 10)

    def remaining_today(self) -> int:
        """Скільки ще листів можна схвалити сьогодні в поточному режимі."""
        if self.is_followup():
            return self.limit()
        return max(0, self.limit() - self.app.stats.get("sent_today", 0))

    def started(self) -> bool:
        return bool(self.history or self.approved or self.sending)

    def limit_changed(self) -> None:
        save_env({"DAILY_LIMIT": str(self.limit())})
        self.show()
        self.app.update_badges()
        self.app.pages["home"].refresh()

    def refresh(self) -> None:
        s = self.app.stats
        self.mode.configure(values=[f"Нові листи · {s['new']}" if s["new"] else "Нові листи",
                                    f"Нагадування · {s['followup']}" if s["followup"] else "Нагадування"])
        self.mode.set(next(v for v in self.mode.cget("values") if v.startswith(self.mode_value)))
        if not self.started():
            self.load()
        else:
            self.show()

    def on_show(self) -> None:
        self.refresh()
        if self.current() and not self.sending:
            self.body_box.focus_set()

    def open_mode(self, followup: bool) -> None:
        self.app.show_page("letters")
        self.change_mode("Нагадування" if followup else "Нові листи")

    def change_mode(self, value: str) -> None:
        value = "Нагадування" if value.startswith("Нагадування") else "Нові листи"
        if value != self.mode_value and self.approved and not self.sending:
            if not messagebox.askyesno(APP_TITLE, f"Схвалені листи ({len(self.approved)}) ще не надіслано.\n"
                                                  "Перейти без надсилання? Схвалення скасується."):
                self.refresh()
                return
        if self.sending:
            self.app.notify("Зачекай, поки завершиться надсилання", "warn")
            self.refresh()
            return
        self.mode_value = value
        self.history, self.approved = [], []
        self.refresh()

    def load(self) -> None:
        self.queue_rows = read_queue()
        self.candidates = (followup_candidates(self.queue_rows) if self.is_followup()
                           else new_letter_candidates(self.queue_rows))
        self.idx, self.approved, self.history = 0, [], []
        self.show()

    def current(self) -> dict | None:
        return self.candidates[self.idx] if self.idx < len(self.candidates) else None

    def make_msg(self, r: dict, followup: bool | None = None):
        followup = self.is_followup() if followup is None else followup
        if followup:
            subj = r["subject"] if r["subject"].lower().startswith("re:") else f"Re: {r['subject']}"
            return O.build(r["email"], subj, r.get("fu_body") or O.render(O.FOLLOWUP, r), r["message_id"])
        return O.build(r["email"], r["subject"], r["body"])

    # --- відображення ---

    def show_empty(self, title: str, text: str, btn: str | None = None, action=None) -> None:
        self.card.grid_remove()
        self.empty.grid()
        self.empty_title.configure(text=title)
        self.empty_text.configure(text=text)
        if btn:
            self.empty_btn.configure(text=btn, command=action)
            self.empty_btn.grid()
        else:
            self.empty_btn.grid_remove()

    def show(self) -> None:
        self.update_side()
        r = self.current()
        cap = self.remaining_today()
        s = self.app.stats
        n = len(self.candidates)
        self.position.configure(text=f"Лист {min(self.idx + 1, n)} з {n}" if n else "")

        if self.sending:
            self.show_empty("Надсилаю листи…", "Прогрес видно праворуч і в рядку стану внизу. "
                                               "Можна працювати в інших розділах.")
            return
        if r is None or len(self.approved) >= cap:
            if not self.candidates and self.is_followup():
                self.show_empty("Нагадувати поки нікому",
                                f"Нагадування з'являються тут через {O.FOLLOWUP_DAYS} дні після листа, "
                                "якщо компанія не відповіла. Надсилається в тому ж ланцюжку листів.")
            elif not self.candidates and s["unprepared"]:
                self.show_empty("Черга листів порожня",
                                f"У базі {plural(s['unprepared'], 'нова компанія', 'нові компанії', 'нових компаній')} "
                                "без листа. Програма складе персональні листи за кілька хвилин.",
                                "Скласти листи", self.prepare)
            elif not self.candidates:
                self.show_empty("Черга листів порожня", "Усім компаніям з бази вже написали. Знайди нові.",
                                "До пошуку", lambda: self.app.show_page("search"))
            elif cap == 0 and not self.approved:
                self.show_empty("Денний ліміт виконано",
                                f"Сьогодні вже надіслано {plural(s['sent_today'], 'лист', 'листи', 'листів')}. "
                                "Продовжуй завтра або збільш ліміт угорі праворуч.")
            elif self.approved:
                self.show_empty("Готово до відправки" if r else "Ти переглянув усі листи",
                                f"Схвалено {plural(len(self.approved), 'лист', 'листи', 'листів')}. "
                                "Натисни «Надіслати» праворуч." +
                                (" Решту переглянеш наступного разу." if r else ""),
                                "← Повернутися до останнього", self.back)
            else:
                self.show_empty("Ти переглянув усі листи", "Листи, відкладені на «Пізніше», з'являться знову "
                                                           "наступного разу.", "Почати спочатку", self.load)
            return

        self.empty.grid_remove()
        self.card.grid()
        m = self.make_msg(r)
        self.company.configure(text=r.get("short_name") or r.get("name"))
        parts = [r.get("name", ""), r.get("city", ""), r.get("services") or "послуги не визначені",
                 f"★ {r.get('rating') or '—'} ({r.get('reviews') or 0} відгуків)"]
        if r.get("telegram"):
            parts.append("є Telegram")
        if self.is_followup():
            parts.append(f"лист надіслано {r.get('sent_at', '')[:10]}")
        self.meta.configure(text="  ·  ".join(p for p in parts if p))
        self.site_btn.configure(state="normal" if r.get("website") else "disabled")
        self.subject.configure(state="normal")
        for w in (self.to, self.subject):
            w.delete(0, "end")
        self.to.insert(0, r["email"])
        self.subject.insert(0, str(m["Subject"]))
        self.subject.configure(state="disabled" if self.is_followup() else "normal")
        self.body_box.delete("1.0", "end")
        self.body_box.insert("1.0", m.get_content().rstrip())
        self.back_btn.configure(state="normal" if self.history else "disabled")

    def update_side(self) -> None:
        for w in self.approved_list.winfo_children():
            w.destroy()
        cap = self.remaining_today()
        for i, r in enumerate(self.approved):
            line = ctk.CTkFrame(self.approved_list, fg_color=CARD_2, corner_radius=8)
            line.grid(row=i, column=0, sticky="ew", pady=2)
            line.grid_columnconfigure(0, weight=1)
            mark = r.get("_sent", "")
            ctk.CTkLabel(line, text=f"{mark} {r.get('short_name') or r.get('name')}".strip(), anchor="w").grid(
                row=0, column=0, sticky="ew", padx=10, pady=(4, 0))
            ctk.CTkLabel(line, text=r["email"], anchor="w", text_color=MUTED, font=self.app.font(11)).grid(
                row=1, column=0, sticky="ew", padx=10, pady=(0, 4))
            if not self.sending:
                ctk.CTkButton(line, text="✕", width=26, height=26, fg_color="transparent", hover_color=NAV_HOVER,
                              text_color=MUTED, command=lambda r=r: self.unapprove(r)).grid(
                    row=0, column=1, rowspan=2, padx=4)
        n = len(self.approved)
        kind = "нагадування" if self.is_followup() else "лист"
        if self.sending:
            self.side_info.configure(text="Надсилання…")
        elif n:
            self.side_info.configure(text=f"Схвалено {n} з {cap} на сьогодні")
        else:
            self.side_info.configure(text=f"Схвалюй листи зліва, вони з'являться тут. "
                                          f"Сьогодні можна ще {cap}.")
        word = (plural(n, "нагадування", "нагадування", "нагадувань") if kind == "нагадування"
                else plural(n, "лист", "листи", "листів"))
        self.send_btn.configure(text=f"Надіслати {word}" if n else "Надіслати",
                                state="normal" if n and not self.sending else "disabled")
        if n and not self.sending:
            mins = round((n - 1) * (O.DELAY_MIN + O.DELAY_MAX) / 2 / 60)
            self.send_hint.configure(text=f"З {O.EMAIL_USER or '— (пошту не налаштовано)'}. "
                                          f"Пауза між листами {O.DELAY_MIN}–{O.DELAY_MAX} с"
                                          + (f", разом ≈ {mins} хв." if mins else "."))
        else:
            self.send_hint.configure(text="")

    # --- дії з карткою ---

    def shortcut(self, action: str) -> None:
        if self.sending or not self.card.winfo_ismapped():
            if action == "back" and self.history and not self.sending:
                self.back()
            return
        {"approve": self.approve, "later": self.later, "back": self.back}[action]()

    def save_edits(self, r: dict) -> None:
        fields = {"email": self.to.get().strip()}
        body = self.body_box.get("1.0", "end").rstrip()
        if self.is_followup():
            if body != O.render(O.FOLLOWUP, r).rstrip():
                fields["fu_body"] = body
        else:
            fields.update(subject=self.subject.get().strip(), body=body)
        if any(r.get(k, "") != v for k, v in fields.items()):
            save_row(r, **fields)

    def approve(self) -> None:
        r = self.current()
        if not r:
            return
        if "@" not in self.to.get():
            self.app.notify("Перевір адресу в полі «Кому»", "warn")
            return
        try:
            self.save_edits(r)
        except RuntimeError as e:
            self.app.notify(str(e), "error")
            return
        self.approved.append(r)
        self.history.append(("approve", r, {}))
        self.idx += 1
        self.show()
        self.app.update_badges()

    def later(self) -> None:
        r = self.current()
        if not r:
            return
        self.history.append(("later", r, {}))
        self.idx += 1
        self.show()

    def skip(self) -> None:
        r = self.current()
        if not r:
            return
        field = "followup_at" if self.is_followup() else "send"
        prev = {field: r.get(field, "")}
        try:
            save_row(r, **{field: "skipped" if self.is_followup() else "no"})
        except RuntimeError as e:
            self.app.notify(str(e), "error")
            return
        self.history.append(("skip", r, prev))
        self.app.notify(f"Більше не писатимемо: {r.get('short_name')}. Скасувати — «← Назад»")
        self.idx += 1
        self.show()

    def back(self) -> None:
        if not self.history:
            return
        action, r, prev = self.history.pop()
        if action == "approve" and r in self.approved:
            self.approved.remove(r)
        elif action == "skip":
            try:
                save_row(r, **prev)
            except RuntimeError as e:
                self.app.notify(str(e), "error")
        self.idx = self.candidates.index(r) if r in self.candidates else max(0, self.idx - 1)
        self.show()

    def unapprove(self, r: dict) -> None:
        if r in self.approved:
            self.approved.remove(r)
        # повертаємо лист у перегляд: ставимо його перед поточним
        if r in self.candidates:
            self.candidates.remove(r)
            self.idx = max(0, self.idx - 1)
            self.candidates.insert(self.idx, r)
        self.history = [h for h in self.history if h[1] is not r]
        self.show()

    def open_site(self) -> None:
        r = self.current()
        if r and r.get("website"):
            webbrowser.open(r["website"])

    def prepare(self) -> None:
        def job():
            self.app.run_script(["outreach.py", "prepare"])
            self.app.notify("Листи складено", "ok")
        self.app.run_bg("Складаю листи (визначаю послуги на сайтах, кілька хвилин)", job)

    # --- надсилання ---

    def send(self) -> None:
        if not self.approved:
            return
        if not (O.EMAIL_USER and O.EMAIL_PASS):
            self.app.notify("Додай Gmail і пароль застосунку в «Налаштуваннях»", "warn")
            self.app.show_page("settings")
            return
        if self.app.busy:
            self.app.notify("Зачекай, поки завершиться попередня операція", "warn")
            return
        n = len(self.approved)
        what = (plural(n, "нагадування", "нагадування", "нагадувань") if self.is_followup()
                else plural(n, "лист", "листи", "листів"))
        if not messagebox.askyesno(APP_TITLE, f"Надіслати {what} з {O.EMAIL_USER}?\n\n"
                                              f"Між листами буде пауза {O.DELAY_MIN}–{O.DELAY_MAX} с. "
                                              "Надсилання можна зупинити."):
            return
        batch, followup = list(self.approved), self.is_followup()
        self.stop_flag.clear()

        def mark(r, sign):
            r["_sent"] = sign
            self.app.post("call", self.update_side)

        def job():
            smtp = O.smtp_connect()
            sent = 0
            try:
                for i, r in enumerate(batch, 1):
                    if self.stop_flag.is_set():
                        self.app.notify(f"Зупинено. Надіслано {sent}, решта лишилась у черзі", "warn")
                        break
                    self.app.post("status", f"Надсилаю {i}/{len(batch)}: {r.get('short_name')}")
                    msg = self.make_msg(r, followup)
                    try:
                        smtp.send_message(msg)
                    except O.smtplib.SMTPServerDisconnected:
                        smtp = O.smtp_connect()
                        smtp.send_message(msg)
                    except O.smtplib.SMTPRecipientsRefused:
                        save_row(r, status="bounced")
                        mark(r, "✕")
                        self.app.notify(f"Адреса не існує: {r['email']}", "warn")
                        continue
                    now = datetime.now().isoformat(timespec="minutes")
                    if followup:
                        save_row(r, status="followed_up", followup_at=now)
                    else:
                        save_row(r, status="sent", sent_at=now, message_id=msg["Message-ID"])
                    sent += 1
                    mark(r, "✓")
                    self.app.log(f"📨 {i}/{len(batch)} → {r.get('short_name')} <{r['email']}>")
                    self.app.post("progress", i / len(batch))
                    if i < len(batch):
                        wait = random.randint(O.DELAY_MIN, O.DELAY_MAX)
                        for left in range(wait, 0, -1):  # пауза, яку можна перервати
                            if self.stop_flag.is_set():
                                break
                            self.app.post("status", f"Надіслано {i}/{len(batch)}. Наступний лист через {left} с")
                            time.sleep(1)
                else:
                    self.app.notify(f"Надіслано {plural(sent, 'лист', 'листи', 'листів')}", "ok")
            finally:
                try:
                    smtp.quit()
                except Exception:
                    pass
                self.app.post("call", self.after_send)

        if self.app.run_bg("Надсилаю листи", job):
            self.sending = True
            self.stop_btn.grid()
            self.show()

    def after_send(self) -> None:
        self.sending = False
        self.stop_btn.grid_remove()
        for r in self.approved:
            r.pop("_sent", None)
        self.approved, self.history = [], []
        self.load()


# ---------- Telegram ----------

class TelegramPage(Page):
    title = "Telegram"
    subtitle = "Компанії, яким краще написати в Telegram. Текст уже готовий, надсилаєш сам."

    def build(self, body) -> None:
        app = self.app
        self.rows: list[dict] = []
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(2, weight=1)

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.progress = ctk.CTkLabel(bar, text="", font=app.font(14, "bold"))
        self.progress.pack(side="left")
        self.n = ctk.CTkEntry(bar, width=50, justify="center")
        self.n.insert(0, os.getenv("TG_PER_DAY") or "5")
        self.n.pack(side="right")
        self.n.bind("<FocusOut>", lambda e: self.per_day_changed())
        self.n.bind("<Return>", lambda e: self.per_day_changed())
        ctk.CTkLabel(bar, text="Повідомлень на день:").pack(side="right", padx=8)

        steps = card(body)
        steps.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        for i, text in enumerate(["Натисни «Відкрити й скопіювати»: текст скопіюється, відкриється чат.",
                                  "Переконайся, що акаунт справді належить компанії. Встав текст (Ctrl+V) і надішли.",
                                  "Натисни «Написав». Якщо акаунт чужий — «Не той акаунт», компанії підемо листом."], 1):
            ctk.CTkLabel(steps, text=f"{i}.  {text}", anchor="w", text_color=MUTED).pack(
                fill="x", padx=16, pady=(10 if i == 1 else 0, 10 if i == 3 else 2))

        self.list = ctk.CTkScrollableFrame(body, fg_color="transparent")
        self.list.grid(row=2, column=0, sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

    def per_day(self) -> int:
        return int_of(self.n, 5)

    def per_day_changed(self) -> None:
        save_env({"TG_PER_DAY": str(self.per_day())})
        self.app.refresh_all()

    def refresh(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = read_queue()
        done = len(tg_done_today(self.rows))
        n = self.per_day()
        todo = tg_pool(self.rows)[:max(0, n - done)]
        self.progress.configure(text=f"Сьогодні написано {done} з {n}",
                                text_color=OK_TEXT if done >= n else TEXT)
        if not todo:
            box = card(self.list)
            box.grid(sticky="ew", pady=4)
            if done >= n and tg_pool(self.rows):
                title, text = "На сьогодні все ✓", "Наступні компанії з'являться завтра. Або збільш кількість угорі."
            else:
                title, text = "Немає компаній з Telegram", ("Нові з'являться після пошуку і складання листів. "
                                                             "Компаніям без Telegram пишемо листом.")
            ctk.CTkLabel(box, text=title, font=self.app.font(16, "bold")).pack(pady=(24, 4))
            ctk.CTkLabel(box, text=text, text_color=MUTED).pack(pady=(0, 24))
        for r in todo:
            self._card(r)

    def _card(self, r: dict) -> None:
        app = self.app
        c = card(self.list)
        c.grid(sticky="ew", pady=5)
        c.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(c, text=r.get("short_name") or r.get("name"), anchor="w", font=app.font(16, "bold")).grid(
            row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
        meta = "  ·  ".join(p for p in (r["telegram"].replace("https://", ""), r.get("city", ""),
                                        r.get("services", ""), f"★ {r.get('rating') or '—'}") if p)
        ctk.CTkLabel(c, text=meta, anchor="w", text_color=MUTED).grid(row=1, column=0, sticky="ew", padx=16)
        text = ctk.CTkTextbox(c, height=135, wrap="word", fg_color=CARD_2)
        text.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=8)
        text.insert("1.0", r.get("tg_text", ""))
        btns = ctk.CTkFrame(c, fg_color="transparent")
        btns.grid(row=3, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 12))

        def open_copy():
            app.clipboard_clear()
            app.clipboard_append(text.get("1.0", "end").strip())
            webbrowser.open(r["telegram"])
            app.notify(f"Текст для {r.get('short_name')} скопійовано, встав його в чат (Ctrl+V)", "ok")

        def done():
            app.guarded(save_row, r, status="telegram", tg_status=f"sent {today_str()}")
            app.refresh_all()

        def wrong():
            app.guarded(save_row, r, telegram="", tg_status=f"wrong {today_str()}")
            app.notify(f"{r.get('short_name')}: Telegram прибрано" +
                       (", компанія лишилась у черзі листів" if r.get("email") else ""))
            app.refresh_all()

        button(btns, "Відкрити й скопіювати", open_copy, width=180).pack(side="left")
        if r.get("website"):
            button(btns, "Сайт ↗", lambda: webbrowser.open(r["website"]), "ghost", width=80).pack(side="left", padx=6)
        button(btns, "✓  Написав", done, "success", width=120).pack(side="right")
        button(btns, "Не той акаунт", wrong, "secondary", width=130).pack(side="right", padx=8)


# ---------- Відповіді ----------

class RepliesPage(Page):
    title = "Відповіді"
    subtitle = "Шукає у вхідних Gmail листи від компаній, яким ти писав. Відповідай їм зі своєї пошти."

    def build(self, body) -> None:
        self.check_btn = button(self.actions, "Перевірити пошту", self.check, width=170, height=38,
                                font=self.app.font(14, "bold"))
        self.check_btn.pack(side="right")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)
        self.tiles = ctk.CTkFrame(body, fg_color="transparent")
        self.tiles.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        self.list = ctk.CTkScrollableFrame(body, fg_color="transparent")
        self.list.grid(row=1, column=0, sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

    def on_busy(self, busy: bool) -> None:
        self.check_btn.configure(state="disabled" if busy else "normal")

    def refresh(self) -> None:
        app = self.app
        rows = O.read_csv(O.QUEUE)
        st = Counter(r.get("status") for r in rows)
        emailed = st.get("sent", 0) + st.get("followed_up", 0) + st.get("replied", 0)
        tiles(self.tiles, [
            ("Чекають відповіді", st.get("sent", 0) + st.get("followed_up", 0), "лист надіслано, тиша"),
            ("Відповіли", st.get("replied", 0), "напиши їм у відповідь"),
            ("Конверсія", f"{st.get('replied', 0) / emailed:.0%}" if emailed else "—", "відповідей на листи"),
            ("Не дійшли", st.get("bounced", 0), "адреса не існує"),
        ], app)

        for w in self.list.winfo_children():
            w.destroy()
        replied = sorted((r for r in rows if r.get("status") == "replied"),
                         key=lambda r: r.get("replied_at", ""), reverse=True)
        ctk.CTkLabel(self.list, text="Хто відповів", font=app.font(16, "bold"), anchor="w").grid(
            sticky="ew", pady=(0, 6))
        if not replied:
            ctk.CTkLabel(self.list, text="Поки нікого. Натисни «Перевірити пошту», щоб оновити.",
                         text_color=MUTED, anchor="w").grid(sticky="ew")
        for r in replied:
            c = card(self.list)
            c.grid(sticky="ew", pady=3)
            c.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(c, text=r.get("short_name") or r.get("name"), anchor="w", font=app.font(14, "bold")).grid(
                row=0, column=0, sticky="ew", padx=16, pady=(10, 0))
            ctk.CTkLabel(c, text=f"{r['email']}  ·  написали {r.get('sent_at', '')[:10]}  ·  "
                                 f"відповіли {r.get('replied_at', '')[:10]}", anchor="w", text_color=MUTED).grid(
                row=1, column=0, sticky="ew", padx=16, pady=(0, 10))
            url = f"https://mail.google.com/mail/u/0/#search/{quote('from:' + r['email'])}"
            button(c, "Відкрити в Gmail ↗", lambda u=url: webbrowser.open(u), "secondary", width=160).grid(
                row=0, column=1, rowspan=2, padx=16)

    def check(self) -> None:
        if not (O.EMAIL_USER and O.EMAIL_PASS):
            self.app.notify("Додай Gmail і пароль застосунку в «Налаштуваннях»", "warn")
            self.app.show_page("settings")
            return

        def job():
            names = O.cmd_check(None) or []
            if names:
                self.app.notify(f"Нових відповідей: {len(names)} — " + ", ".join(names), "ok")
            else:
                self.app.notify("Нових відповідей немає")
        self.app.run_bg("Перевіряю пошту", job)


# ---------- Шаблони ----------

TEMPLATE_TABS = {  # вкладка -> (шаблон тексту, шаблон теми, пояснення)
    "Лист": ("BODY", "SUBJECT", "Перший лист компанії. Складається для кожної компанії кнопкою «Скласти листи»."),
    "Нагадування": ("FOLLOWUP", None, f"Надсилається через {O.FOLLOWUP_DAYS} дні без відповіді, у тому ж ланцюжку "
                                      "листів, з темою «Re: …» першого листа."),
    "Telegram": ("TG_TEXT", None, "Текст для повідомлення в Telegram, яке ти надсилаєш вручну."),
}
QUEUE_FIELD = {"SUBJECT": "subject", "BODY": "body", "TG_TEXT": "tg_text"}  # нагадування складається при надсиланні
SAMPLE_ROW = {"short_name": "Orbit SMM", "city": "Львів", "services": "контекстну рекламу, SMM"}


class TemplatesPage(Page):
    title = "Шаблони"
    subtitle = "Тексти листів і повідомлень. Змінні у фігурних дужках замінюються даними кожної компанії."

    def build(self, body) -> None:
        app = self.app
        self.drafts = {k: getattr(O, k) for k in O.TEMPLATE_KEYS}
        self.tab = "Лист"
        self.samples: list[dict] = []
        self.sample_idx = 0
        self._preview_job = None
        self.last_field = None

        body.grid_columnconfigure((0, 1), weight=1, uniform="col")
        body.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.tabs = ctk.CTkSegmentedButton(bar, values=list(TEMPLATE_TABS), command=self.switch,
                                           font=app.font(13, "bold"), height=34)
        self.tabs.set(self.tab)
        self.tabs.pack(side="left")
        self.tab_hint = ctk.CTkLabel(bar, text="", text_color=MUTED, justify="left", anchor="w")
        self.tab_hint.pack(side="left", padx=16, fill="x", expand=True)

        # --- редактор ---
        ed = card(body)
        ed.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        ed.grid_columnconfigure(0, weight=1)
        ed.grid_rowconfigure(4, weight=1)
        ctk.CTkLabel(ed, text="Шаблон", font=app.font(15, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        self.subject_lbl = ctk.CTkLabel(ed, text="Тема листа", text_color=MUTED, anchor="w")
        self.subject_lbl.grid(row=1, column=0, sticky="ew", padx=16)
        self.subject = ctk.CTkEntry(ed, fg_color=CARD_2)
        self.subject.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))

        chips = ctk.CTkFrame(ed, fg_color="transparent")
        chips.grid(row=3, column=0, sticky="ew", padx=12)
        ctk.CTkLabel(chips, text="Вставити змінну:", text_color=MUTED).grid(row=0, column=0, columnspan=3,
                                                                          sticky="w", padx=4)
        for i, (var, desc) in enumerate(O.TEMPLATE_VARS.items()):
            b = ctk.CTkButton(chips, text="{" + var + "}", height=24, corner_radius=12, fg_color=CARD_2,
                              hover_color=SECONDARY_HOVER, text_color=ACCENT_TEXT, font=app.font(12),
                              command=lambda v=var: self.insert_var(v))
            b.grid(row=1 + i // 3, column=i % 3, sticky="ew", padx=3, pady=2)
            b.bind("<Enter>", lambda e, v=var, d=desc: self.var_hint.configure(text=f"{{{v}}} — {d}"))
            b.bind("<Leave>", lambda e: self.var_hint.configure(text=self.VAR_HINT))
        chips.grid_columnconfigure((0, 1, 2), weight=1)
        self.var_hint = ctk.CTkLabel(chips, text=self.VAR_HINT, text_color=MUTED, font=app.font(11), anchor="w")
        self.var_hint.grid(row=3, column=0, columnspan=3, sticky="ew", padx=4)

        self.body_box = ctk.CTkTextbox(ed, wrap="word", font=app.font(14), fg_color=CARD_2, undo=True)
        self.body_box.grid(row=4, column=0, sticky="nsew", padx=16, pady=(6, 4))
        self.error = ctk.CTkLabel(ed, text="", text_color=ERR_TEXT, anchor="w", justify="left", wraplength=480)
        self.error.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 10))

        for w in (self.subject, self.body_box):
            for seq in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
                w.bind(seq, lambda e: self.changed(), add=True)
            w.bind("<FocusIn>", lambda e, w=w: setattr(self, "last_field", w), add=True)

        # --- попередній перегляд ---
        pv = card(body)
        pv.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        pv.grid_columnconfigure(0, weight=1)
        pv.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(pv, text="Як це побачить компанія", font=app.font(15, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
        button(pv, "Інша компанія ↻", self.next_sample, "ghost", width=140).grid(
            row=0, column=1, padx=10, pady=(12, 0))
        self.sample_lbl = ctk.CTkLabel(pv, text="", text_color=MUTED, anchor="w")
        self.sample_lbl.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16)
        self.pv_subject = ctk.CTkLabel(pv, text="", anchor="w", justify="left", font=app.font(14, "bold"),
                                       wraplength=480)
        self.pv_subject.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 0))
        self.preview = ctk.CTkTextbox(pv, wrap="word", font=app.font(14), fg_color=CARD_2)
        self.preview.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=16, pady=(6, 14))
        self.preview.configure(state="disabled")

        # --- кнопки ---
        bottom = ctk.CTkFrame(body, fg_color="transparent")
        bottom.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.save_btn = button(bottom, "Зберегти шаблони", self.save, width=170, height=38,
                               font=app.font(14, "bold"))
        self.save_btn.pack(side="left")
        self.revert_btn = button(bottom, "Скасувати зміни", self.revert, "secondary", width=150)
        self.revert_btn.pack(side="left", padx=10)
        self.dirty_lbl = ctk.CTkLabel(bottom, text="", text_color=WARN_TEXT)
        self.dirty_lbl.pack(side="left", padx=6)
        button(bottom, "Повернути стандартний текст", self.reset_default, "ghost", width=220).pack(side="right")

        self.load_tab()

    VAR_HINT = "Наведи на змінну, щоб побачити, що вона означає."

    # --- редактор ---

    def keys(self) -> tuple[str, str | None]:
        body_key, subj_key, _ = TEMPLATE_TABS[self.tab]
        return body_key, subj_key

    def store_current(self) -> None:
        body_key, subj_key = self.keys()
        self.drafts[body_key] = self.body_box.get("1.0", "end-1c")
        if subj_key:
            self.drafts[subj_key] = self.subject.get()

    def load_tab(self) -> None:
        body_key, subj_key = self.keys()
        self.tab_hint.configure(text=TEMPLATE_TABS[self.tab][2])
        if subj_key:
            self.subject_lbl.grid()
            self.subject.grid()
            self.subject.delete(0, "end")
            self.subject.insert(0, self.drafts[subj_key])
        else:
            self.subject_lbl.grid_remove()
            self.subject.grid_remove()
        self.body_box.delete("1.0", "end")
        self.body_box.insert("1.0", self.drafts[body_key])
        self.body_box.edit_reset()
        self.changed(now=True)

    def switch(self, value: str) -> None:
        self.store_current()
        self.tab = value
        self.load_tab()

    def insert_var(self, var: str) -> None:
        w = self.last_field if self.last_field is not None else self.body_box
        if w is self.subject and not self.keys()[1]:
            w = self.body_box
        w.insert("insert", "{" + var + "}")
        w.focus_set()
        self.changed()

    def highlight(self) -> None:
        tb = self.body_box
        dark = ctk.get_appearance_mode() == "Dark"
        tb.tag_config("var", foreground=ACCENT_TEXT[dark])
        tb.tag_config("bad", foreground=ERR_TEXT[dark])
        tb.tag_remove("var", "1.0", "end")
        tb.tag_remove("bad", "1.0", "end")
        text = tb.get("1.0", "end-1c")
        for m in re.finditer(r"(?<!\{)\{(\w*)\}(?!\})", text):
            tag = "var" if m.group(1) in O.TEMPLATE_VARS else "bad"
            tb.tag_add(tag, f"1.0+{m.start()}c", f"1.0+{m.end()}c")

    def errors(self) -> dict[str, str]:
        names = {"SUBJECT": "Тема листа", "BODY": "Лист", "FOLLOWUP": "Нагадування", "TG_TEXT": "Telegram"}
        out = {}
        for k in O.TEMPLATE_KEYS:
            if not self.drafts[k].strip():
                out[k] = f"{names[k]}: текст порожній"
            elif err := O.check_template(self.drafts[k]):
                out[k] = f"{names[k]}: {err}"
        return out

    def dirty(self) -> bool:
        return any(self.drafts[k] != getattr(O, k) for k in O.TEMPLATE_KEYS)

    def changed(self, now: bool = False) -> None:
        """Після будь-якої правки: підсвітка, помилки, попередній перегляд (з невеликою затримкою)."""
        if self._preview_job:
            self.app.after_cancel(self._preview_job)
            self._preview_job = None
        if now:
            self._update()
        else:
            self._preview_job = self.app.after(250, self._update)

    def _update(self) -> None:
        self._preview_job = None
        self.store_current()
        self.highlight()
        errs = self.errors()
        body_key, subj_key = self.keys()
        here = [errs[k] for k in (subj_key, body_key) if k in errs]
        other = [e for k, e in errs.items() if k not in (subj_key, body_key)]
        self.error.configure(text="\n".join(here + (["Помилка в іншій вкладці — " + other[0]] if other else [])))
        dirty = self.dirty()
        can_save = dirty and not errs
        self.save_btn.configure(state="normal" if can_save else "disabled",
                                fg_color=ctk.ThemeManager.theme["CTkButton"]["fg_color"] if can_save else SECONDARY)
        self.revert_btn.configure(state="normal" if dirty else "disabled")
        self.dirty_lbl.configure(text="Є незбережені зміни" if dirty else "")
        self.render_preview(errs)

    # --- попередній перегляд ---

    def refresh(self) -> None:
        rows = [r for r in read_queue() if r.get("status") == "pending" and r.get("email")]
        self.samples = O.by_priority(rows)[:30] or [SAMPLE_ROW]
        self.sample_idx %= len(self.samples)
        self.changed(now=True)

    def next_sample(self) -> None:
        if self.samples:
            self.sample_idx = (self.sample_idx + 1) % len(self.samples)
            self.changed(now=True)

    def render_preview(self, errs: dict) -> None:
        r = self.samples[self.sample_idx] if self.samples else SAMPLE_ROW
        demo = " (приклад)" if r is SAMPLE_ROW else ""
        self.sample_lbl.configure(text=f"{r['short_name']} · {r.get('city') or 'місто невідоме'} · "
                                       f"{r.get('services') or 'послуги не визначені'}{demo}")
        body_key, subj_key = self.keys()
        subject_tpl = self.drafts["SUBJECT"]

        def safe(tpl: str) -> str:
            try:
                return O.render(tpl, r)
            except (KeyError, ValueError, IndexError):
                return "⚠ Виправ помилку в шаблоні, щоб побачити результат"

        if self.tab == "Лист":
            subj = "Тема: " + safe(subject_tpl)
        elif self.tab == "Нагадування":
            subj = "Тема: Re: " + safe(subject_tpl)
        else:
            subj = f"Telegram: {r.get('telegram') or 't.me/…'}"
        self.pv_subject.configure(text=subj)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", safe(self.drafts[body_key]))
        self.preview.configure(state="disabled")

    # --- збереження ---

    def revert(self) -> None:
        self.drafts = {k: getattr(O, k) for k in O.TEMPLATE_KEYS}
        self.load_tab()

    def reset_default(self) -> None:
        body_key, subj_key = self.keys()
        for k in (body_key, subj_key):
            if k:
                self.drafts[k] = O.DEFAULT_TEMPLATES[k]
        self.load_tab()
        self.app.notify("Повернуто стандартний текст. Натисни «Зберегти шаблони», щоб застосувати")

    def save(self) -> None:
        self.store_current()
        errs = self.errors()
        if errs:
            self.app.notify(next(iter(errs.values())), "error")
            return
        old = {k: getattr(O, k) for k in O.TEMPLATE_KEYS}
        try:
            O.save_templates(self.drafts)
        except OSError as e:
            self.app.notify(f"Не вдалося зберегти {O.TEMPLATES_FILE}: {e}", "error")
            return
        self.drafts = {k: getattr(O, k) for k in O.TEMPLATE_KEYS}
        msg = "Шаблони збережено"
        if self.app.pages["letters"].sending:
            msg += ". Черга не оновлювалась, бо зараз надсилаються листи"
        else:
            updated = self.apply_to_queue(old)
            if updated:
                msg += f", оновлено листів у черзі: {updated}"
        self.load_tab()
        self.app.notify(msg, "ok")
        self.app.refresh_all()

    def apply_to_queue(self, old: dict) -> int:
        """Переписує вже складені (ще не надіслані) листи під нові шаблони.

        Поле оновлюється, лише якщо його текст досі збігається зі старим шаблоном,
        тобто ти його не редагував вручну.
        """
        changed = [k for k in QUEUE_FIELD if old[k] != getattr(O, k)]
        if not changed:
            return 0
        with QUEUE_LOCK:
            rows = O.read_csv(O.QUEUE)
            plan, edited = [], 0
            for r in rows:
                if r.get("status") != "pending":
                    continue
                upd, kept = {}, False
                for k in changed:
                    f = QUEUE_FIELD[k]
                    try:
                        same = r.get(f, "") == O.render(old[k], r)
                    except (KeyError, ValueError, IndexError):
                        same = False
                    if same:
                        upd[f] = O.render(getattr(O, k), r)
                    else:
                        kept = True
                if upd:
                    plan.append((r, upd))
                edited += kept
            if not plan:
                if edited:
                    self.app.notify(f"Листи в черзі ({edited}) редагувались вручну або складені за іншим "
                                    "підписом, тож лишились як були")
                return 0
            question = (f"Оновити {plural(len(plan), 'складений лист', 'складені листи', 'складених листів')} "
                        "у черзі під новий шаблон?")
            if edited:
                question += (f"\n\n{plural(edited, 'лист відрізняється', 'листи відрізняються', 'листів відрізняються')} "
                             "від старого шаблону (ти їх редагував) — їх не чіпатиму.")
            if not messagebox.askyesno(APP_TITLE, question):
                return 0
            for r, upd in plan:
                r.update(upd)
            try:
                O.write_queue(rows)
            except PermissionError:
                self.app.notify(f"Не вдалося оновити {O.QUEUE}: файл відкритий в іншій програмі (Excel?)", "error")
                return 0
        return len(plan)


# ---------- Налаштування ----------

class SettingsPage(Page):
    title = "Налаштування"
    subtitle = "Зберігаються лише на цьому комп'ютері, у файлі .env (він не потрапляє в Git)."

    def build(self, body) -> None:
        app = self.app
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        scroll = ctk.CTkScrollableFrame(body, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)
        values = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
        self.entries: dict[str, ctk.CTkEntry] = {}
        self.secrets: list[str] = []
        self.badges: dict[str, ctk.CTkLabel] = {}

        for s_i, (title, hint, fields) in enumerate(SETTINGS):
            c = card(scroll)
            c.grid(row=s_i, column=0, sticky="ew", pady=(0, 10), padx=(0, 8))
            c.grid_columnconfigure(1, weight=1)
            head = ctk.CTkFrame(c, fg_color="transparent")
            head.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 0))
            ctk.CTkLabel(head, text=title, font=app.font(15, "bold")).pack(side="left")
            if any(k in REQUIRED for k, *_ in fields):
                self.badges[title] = ctk.CTkLabel(head, text="", font=app.font(12, "bold"))
                self.badges[title].pack(side="left", padx=10)
            ctk.CTkLabel(c, text=hint, text_color=MUTED, anchor="w").grid(
                row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 6))
            for f_i, (key, label, secret, tip) in enumerate(fields):
                r = 2 + f_i * 2
                ctk.CTkLabel(c, text=label, anchor="w", width=190).grid(row=r, column=0, sticky="w", padx=16, pady=(4, 0))
                e = ctk.CTkEntry(c, show="•" if secret else "", fg_color=CARD_2)
                e.grid(row=r, column=1, sticky="ew", padx=(0, 16), pady=(4, 0))
                e.insert(0, values.get(key) or os.getenv(key, ""))
                e.bind("<KeyRelease>", lambda _e: self.mark_dirty())
                self.entries[key] = e
                if secret:
                    self.secrets.append(key)
                if tip:
                    ctk.CTkLabel(c, text=tip, anchor="w", text_color=MUTED, font=app.font(11), height=20).grid(
                        row=r + 1, column=1, sticky="ew", padx=(0, 16), pady=(0, 4))
            ctk.CTkLabel(c, text="", height=4).grid(row=99, column=0)

        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.save_btn = button(bar, "Зберегти", self.save, width=140, height=38, font=app.font(14, "bold"))
        self.save_btn.pack(side="left")
        self.test_btn = button(bar, "Перевірити підключення до пошти", self.test_mail, "secondary", width=260)
        self.test_btn.pack(side="left", padx=10)
        self.dirty_lbl = ctk.CTkLabel(bar, text="", text_color=WARN_TEXT)
        self.dirty_lbl.pack(side="left", padx=6)
        self.show_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(bar, text="Показати ключі", variable=self.show_var, command=self.toggle).pack(side="right")

    def mark_dirty(self) -> None:
        self.dirty_lbl.configure(text="Є незбережені зміни")

    def toggle(self) -> None:
        for key in self.secrets:
            self.entries[key].configure(show="" if self.show_var.get() else "•")

    def refresh(self) -> None:
        for title, _, fields in SETTINGS:
            if title in self.badges:
                ok = all(self.entries[k].get().strip() for k, *_ in fields if k in REQUIRED)
                self.badges[title].configure(text="✓ заповнено" if ok else "потрібно заповнити",
                                             text_color=OK_TEXT if ok else WARN_TEXT)

    def on_busy(self, busy: bool) -> None:
        self.test_btn.configure(state="disabled" if busy else "normal")

    def save(self) -> None:
        values = {k: e.get().strip() for k, e in self.entries.items()}
        values["EMAIL_PASS"] = values["EMAIL_PASS"].replace(" ", "")  # Google показує пароль групами з пробілами
        save_env({k: v or None for k, v in values.items()})  # порожнє поле прибираємо з .env
        reload_config()
        self.dirty_lbl.configure(text="")
        self.app.notify("Налаштування збережено", "ok")
        self.app.refresh_all()

    def test_mail(self) -> None:
        self.save()
        if not (O.EMAIL_USER and O.EMAIL_PASS):
            self.app.notify("Заповни Gmail-адресу і пароль застосунку", "warn")
            return

        def job():
            s = O.smtp_connect()
            s.quit()
            imap = O.imaplib.IMAP4_SSL(O.IMAP_HOST)
            imap.login(O.EMAIL_USER, O.EMAIL_PASS)
            imap.logout()
            self.app.notify("Пошта працює: надсилання і вхідні доступні", "ok")
        self.app.run_bg("Перевіряю підключення до пошти", job)


# ---------- утиліти ----------

def open_file(path: Path) -> None:
    if not path.exists():
        return
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


if __name__ == "__main__":
    App().mainloop()

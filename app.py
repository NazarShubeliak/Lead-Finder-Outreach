"""
Lead Finder & Outreach — графічний інтерфейс (CustomTkinter).

    python app.py

Вкладки:
  Пошук       — знайти компанії через Google Places API і зібрати контакти з їхніх сайтів
  Листи       — скласти персональні листи, переглянути, відредагувати й надіслати
  Telegram    — кому написати вручну сьогодні, з готовим текстом
  Відповіді   — перевірити вхідні, статистика воронки
  Налаштування — ключі та пошта (.env)
"""

import os
import queue
import subprocess
import sys
import threading
import time
import random
import webbrowser
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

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

SETTINGS = [
    ("GOOGLE_PLACES_KEY", "Google Places API key", True),
    ("EMAIL_USER", "Gmail", False),
    ("EMAIL_PASS", "Пароль застосунку Gmail", True),
    ("SENDER_NAME", "Ім'я в листах", False),
    ("SENDER_TG", "Твій Telegram", False),
    ("PORTFOLIO", "Портфоліо", False),
    ("TG_BOT_TOKEN", "Telegram bot token (звіти)", True),
    ("TG_CHAT_ID", "Telegram chat id", False),
    ("SMTP_HOST", "SMTP сервер", False),
    ("SMTP_PORT", "SMTP порт", False),
    ("IMAP_HOST", "IMAP сервер", False),
]

STATUS_LABELS = {
    "pending": "У черзі", "sent": "Надіслано", "followed_up": "Нагадали",
    "replied": "Відповіли", "telegram": "Telegram", "bounced": "Помилка адреси",
}

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


# ---------- конфіг ----------

def reload_config() -> None:
    """Перечитує .env і оновлює налаштування в модулі outreach."""
    load_dotenv(ENV_FILE, override=True)
    g = os.getenv
    O.EMAIL_USER, O.EMAIL_PASS = g("EMAIL_USER", ""), g("EMAIL_PASS", "")
    O.SMTP_HOST, O.SMTP_PORT = g("SMTP_HOST", "smtp.gmail.com"), int(g("SMTP_PORT", "465") or 465)
    O.SMTP_SSL = g("SMTP_SSL", "1") == "1"
    O.IMAP_HOST = g("IMAP_HOST", "imap.gmail.com")
    O.SENDER_NAME, O.SENDER_TG = g("SENDER_NAME", O.SENDER_NAME), g("SENDER_TG", O.SENDER_TG)
    O.PORTFOLIO = g("PORTFOLIO", O.PORTFOLIO)
    O.TG_BOT_TOKEN, O.TG_CHAT_ID = g("TG_BOT_TOKEN", ""), g("TG_CHAT_ID", "")
    O.DELAY_MIN, O.DELAY_MAX = int(g("DELAY_MIN", "60")), int(g("DELAY_MAX", "180"))


def save_env(values: dict) -> None:
    """Оновлює .env, зберігаючи ключі, яких немає у формі."""
    current = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    current.update({k: v for k, v in values.items()})
    lines = [f"{k}={v}" for k, v in current.items() if v is not None]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ---------- головне вікно ----------

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        reload_config()
        self.title(APP_TITLE)
        self.geometry("1180x800")
        self.minsize(1000, 680)

        self.events: queue.Queue = queue.Queue()  # повідомлення з фонових потоків
        self.busy = False

        self.tabs = ctk.CTkTabview(self, anchor="nw")
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(8, 4))
        self.search_tab = SearchTab(self.tabs.add("Пошук"), self)
        self.letters_tab = LettersTab(self.tabs.add("Листи"), self)
        self.tg_tab = TelegramTab(self.tabs.add("Telegram"), self)
        self.replies_tab = RepliesTab(self.tabs.add("Відповіді"), self)
        self.settings_tab = SettingsTab(self.tabs.add("Налаштування"), self)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=12, pady=(0, 10))
        head = ctk.CTkFrame(bottom, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text="Лог", font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.status = ctk.CTkLabel(head, text="Готово", text_color="gray70")
        self.status.pack(side="right")
        self.progress = ctk.CTkProgressBar(head, width=220)
        self.progress.set(0)
        self.progress.pack(side="right", padx=10)
        self.log_box = ctk.CTkTextbox(bottom, height=150, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_box.pack(fill="x", pady=(4, 0))
        self.log_box.configure(state="disabled")

        self.after(100, self._poll)
        self.refresh_all()

    # --- потоки -> інтерфейс ---

    def post(self, kind: str, payload=None) -> None:
        self.events.put((kind, payload))

    def log(self, text: str) -> None:
        self.post("log", text)

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self.log_box.configure(state="normal")
                    self.log_box.insert("end", payload.rstrip() + "\n")
                    self.log_box.see("end")
                    self.log_box.configure(state="disabled")
                elif kind == "status":
                    self.status.configure(text=payload)
                elif kind == "progress":
                    self.progress.set(payload)
                elif kind == "done":
                    self.busy = False
                    self.status.configure(text="Готово")
                    self.progress.set(0)
                    self.refresh_all()
                elif kind == "call":
                    payload()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def run_bg(self, title: str, fn) -> bool:
        """Запускає fn у фоновому потоці. Одночасно лише одна довга операція."""
        if self.busy:
            self.log("⏳ Зачекай, попередня операція ще виконується")
            return False
        self.busy = True
        self.status.configure(text=title)

        def worker():
            try:
                fn()
            except SystemExit as e:
                self.log(f"❌ {e}")
            except Exception as e:
                self.log(f"❌ {type(e).__name__}: {e}")
            finally:
                self.post("done")
        threading.Thread(target=worker, daemon=True).start()
        return True

    def run_script(self, args: list[str]) -> int:
        """Запускає python-скрипт і передає його вивід у лог (викликати з фонового потоку)."""
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.Popen([sys.executable, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", env=env, creationflags=flags)
        for line in p.stdout:
            self.log(line)
        return p.wait()

    def refresh_all(self) -> None:
        for tab in (self.search_tab, self.letters_tab, self.tg_tab, self.replies_tab):
            tab.refresh()


# ---------- Пошук ----------

class SearchTab:
    def __init__(self, parent, app: App):
        self.app = app
        parent.grid_columnconfigure((0, 1), weight=1)
        parent.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(parent, text="Що шукаємо (по рядку)", anchor="w").grid(row=0, column=0, sticky="ew", padx=8)
        ctk.CTkLabel(parent, text="Міста (по рядку)", anchor="w").grid(row=0, column=1, sticky="ew", padx=8)
        self.queries = ctk.CTkTextbox(parent)
        self.queries.grid(row=1, column=0, sticky="nsew", padx=8, pady=4)
        self.queries.insert("1.0", "\n".join(DEFAULT_QUERIES))
        self.cities = ctk.CTkTextbox(parent)
        self.cities.grid(row=1, column=1, sticky="nsew", padx=8, pady=4)
        self.cities.insert("1.0", "\n".join(DEFAULT_CITIES))

        bar = ctk.CTkFrame(parent, fg_color="transparent")
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        ctk.CTkLabel(bar, text="Результатів на запит:").pack(side="left")
        self.max_var = ctk.StringVar(value="20")
        ctk.CTkOptionMenu(bar, values=["20", "40", "60"], variable=self.max_var, width=80,
                          command=lambda _: self.update_estimate()).pack(side="left", padx=6)
        self.estimate = ctk.CTkLabel(bar, text="", text_color="gray70")
        self.estimate.pack(side="left", padx=12)
        self.search_btn = ctk.CTkButton(bar, text="🔎  Шукати", width=150, command=self.start)
        self.search_btn.pack(side="right")
        ctk.CTkButton(bar, text="Відкрити leads.csv", width=150, fg_color="gray30",
                      command=lambda: open_file(Path("leads.csv"))).pack(side="right", padx=8)

        self.summary = ctk.CTkLabel(parent, text="", anchor="w", text_color="gray70")
        self.summary.grid(row=3, column=0, columnspan=2, sticky="ew", padx=8)
        for box in (self.queries, self.cities):
            box.bind("<KeyRelease>", lambda _e: self.update_estimate())
        self.update_estimate()

    def _lines(self, box) -> list[str]:
        return [l.strip() for l in box.get("1.0", "end").splitlines() if l.strip()]

    def update_estimate(self) -> None:
        q, c = self._lines(self.queries), self._lines(self.cities)
        pages = (int(self.max_var.get()) + 19) // 20
        self.estimate.configure(text=f"{len(q)} × {len(c)} = {len(q) * len(c)} запитів, "
                                     f"до {len(q) * len(c) * pages} звернень до API")

    def refresh(self) -> None:
        rows = O.read_csv(Path("leads.csv"))
        if not rows:
            self.summary.configure(text="leads.csv ще порожній")
            return
        st = Counter(r.get("status", "") for r in rows)
        self.summary.configure(
            text=f"У базі: {len(rows)} компаній · з email: {sum(1 for r in rows if r.get('emails'))} · "
                 f"з Telegram: {sum(1 for r in rows if r.get('telegram'))} · "
                 f"без контактів: {st.get('no contacts', 0)} · сайт недоступний: {st.get('site unreachable', 0)}")

    def start(self) -> None:
        if not os.getenv("GOOGLE_PLACES_KEY"):
            self.app.log("❌ Додай Google Places API key у вкладці «Налаштування»")
            return
        queries, cities, mx = self._lines(self.queries), self._lines(self.cities), self.max_var.get()

        def job():
            total = len(cities)
            for i, city in enumerate(cities, 1):
                self.app.post("status", f"Пошук: {city} ({i}/{total})")
                self.app.post("progress", (i - 1) / total)
                args = ["leads.py"]
                for q in queries:
                    args += ["-q", f"{q} {city}"]
                self.app.run_script(args + ["--max", mx])
            self.app.post("progress", 1)
            self.app.log("✅ Пошук завершено. Далі: вкладка «Листи» → «Скласти листи»")
        self.app.run_bg("Пошук…", job)


# ---------- Листи ----------

class LettersTab:
    def __init__(self, parent, app: App):
        self.app = app
        self.queue_rows: list[dict] = []
        self.candidates: list[dict] = []
        self.idx = 0
        self.approved: list[dict] = []
        self.stop_flag = threading.Event()

        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=(0, 6))
        ctk.CTkButton(top, text="Скласти листи з бази", width=170, fg_color="gray30",
                      command=self.prepare).pack(side="left")
        self.mode = ctk.CTkSegmentedButton(top, values=["Нові листи", "Нагадування"],
                                           command=lambda _: self.load())
        self.mode.set("Нові листи")
        self.mode.pack(side="left", padx=12)
        ctk.CTkLabel(top, text="Ліміт:").pack(side="left")
        self.limit = ctk.CTkEntry(top, width=50)
        self.limit.insert(0, "10")
        self.limit.pack(side="left", padx=4)
        ctk.CTkButton(top, text="Почати перевірку", width=150, command=self.load).pack(side="left", padx=8)
        self.today_lbl = ctk.CTkLabel(top, text="", text_color="gray70")
        self.today_lbl.pack(side="right")

        # картка листа
        info = ctk.CTkFrame(parent)
        info.grid(row=1, column=0, sticky="ew", padx=8)
        info.grid_columnconfigure(1, weight=1)
        self.company = ctk.CTkLabel(info, text="Натисни «Почати перевірку»", anchor="w",
                                    font=ctk.CTkFont(size=18, weight="bold"))
        self.company.grid(row=0, column=0, columnspan=3, sticky="ew", padx=12, pady=(10, 2))
        self.meta = ctk.CTkLabel(info, text="", anchor="w", text_color="gray70")
        self.meta.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12)
        self.site_btn = ctk.CTkButton(info, text="Відкрити сайт", width=120, fg_color="gray30",
                                      command=self.open_site)
        self.site_btn.grid(row=1, column=2, padx=12)
        ctk.CTkLabel(info, text="Кому:").grid(row=2, column=0, sticky="w", padx=12, pady=4)
        self.to = ctk.CTkEntry(info)
        self.to.grid(row=2, column=1, columnspan=2, sticky="ew", padx=12, pady=4)
        ctk.CTkLabel(info, text="Тема:").grid(row=3, column=0, sticky="w", padx=12, pady=(0, 10))
        self.subject = ctk.CTkEntry(info)
        self.subject.grid(row=3, column=1, columnspan=2, sticky="ew", padx=12, pady=(0, 10))

        self.body = ctk.CTkTextbox(parent, wrap="word", font=ctk.CTkFont(size=14))
        self.body.grid(row=2, column=0, sticky="nsew", padx=8, pady=6)

        actions = ctk.CTkFrame(parent, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.approve_btn = ctk.CTkButton(actions, text="✓  Схвалити", width=140, fg_color="#2e7d32",
                                         hover_color="#1b5e20", command=self.approve)
        self.approve_btn.pack(side="left")
        self.later_btn = ctk.CTkButton(actions, text="Пізніше", width=110, fg_color="gray30",
                                       command=self.later)
        self.later_btn.pack(side="left", padx=8)
        self.skip_btn = ctk.CTkButton(actions, text="Пропустити назавжди", width=170, fg_color="#8e2b2b",
                                      hover_color="#6d1f1f", command=self.skip)
        self.skip_btn.pack(side="left")
        self.stop_btn = ctk.CTkButton(actions, text="Зупинити", width=100, fg_color="gray30",
                                      command=self.stop_flag.set)
        self.stop_btn.pack(side="right")
        self.send_btn = ctk.CTkButton(actions, text="📨  Надіслати схвалені (0)", width=220,
                                      command=self.send)
        self.send_btn.pack(side="right", padx=8)
        self.counter = ctk.CTkLabel(actions, text="")
        self.counter.pack(side="right", padx=12)
        self.set_card_state(False)

    # --- дані ---

    def refresh(self) -> None:
        rows = O.read_csv(O.QUEUE)
        sent_today = sum(1 for r in rows if (r.get("sent_at") or "").startswith(today_str()))
        pending = sum(1 for r in rows if r.get("status") == "pending" and r.get("send", "yes") == "yes")
        self.today_lbl.configure(text=f"Сьогодні надіслано: {sent_today} · у черзі: {pending}")

    def prepare(self) -> None:
        self.app.run_bg("Складаю листи…",
                        lambda: self.app.run_script(["outreach.py", "prepare"]))

    def is_followup(self) -> bool:
        return self.mode.get() == "Нагадування"

    def load(self) -> None:
        if self.app.busy:
            self.app.log("⏳ Зачекай, триває інша операція")
            return
        self.queue_rows = O.read_csv(O.QUEUE)
        O.ensure_priority(self.queue_rows)
        if self.is_followup():
            cutoff = datetime.now() - timedelta(days=O.FOLLOWUP_DAYS)
            self.candidates = [r for r in self.queue_rows if r["status"] == "sent" and not r.get("followup_at")
                               and r.get("sent_at") and datetime.fromisoformat(r["sent_at"]) <= cutoff]
        else:
            # Компанії з Telegram — в кінець: їм краще написати в Telegram (вкладка «Telegram»),
            # а листи спершу тим, з ким інакше не зв'язатись. Одна компанія — один канал.
            pool = [r for r in self.queue_rows if r["status"] == "pending"
                    and r.get("send", "yes").strip().lower() == "yes" and r["email"]]
            self.candidates = sorted(pool, key=lambda r: (bool(r.get("telegram")), -int(r.get("priority") or 0)))
        self.idx, self.approved = 0, []
        if not self.candidates:
            self.app.log("Нема листів для перевірки" + (" (нагадувати ще рано)" if self.is_followup() else
                                                         " — натисни «Скласти листи з бази»"))
        self.show()

    def make_msg(self, r: dict):
        if self.is_followup():
            subj = r["subject"] if r["subject"].lower().startswith("re:") else f"Re: {r['subject']}"
            return O.build(r["email"], subj, r.get("fu_body") or O.render(O.FOLLOWUP, r), r["message_id"])
        return O.build(r["email"], r["subject"], r["body"])

    def limit_value(self) -> int:
        try:
            return max(1, int(self.limit.get()))
        except ValueError:
            return 10

    def current(self) -> dict | None:
        return self.candidates[self.idx] if self.idx < len(self.candidates) else None

    # --- картка ---

    def set_card_state(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for w in (self.approve_btn, self.later_btn, self.skip_btn, self.site_btn):
            w.configure(state=state)

    def show(self) -> None:
        self.send_btn.configure(text=f"📨  Надіслати схвалені ({len(self.approved)})")
        r = self.current()
        full = len(self.approved) >= self.limit_value()
        self.subject.configure(state="normal")
        for w in (self.to, self.subject):
            w.delete(0, "end")
        self.body.delete("1.0", "end")
        if r is None or full:
            msg = "Ліміт набрано, тисни «Надіслати схвалені»" if full else "Більше листів немає"
            self.company.configure(text=msg if self.candidates else "Натисни «Почати перевірку»")
            self.meta.configure(text="")
            self.counter.configure(text=f"Схвалено {len(self.approved)}/{self.limit_value()}")
            self.set_card_state(False)
            return
        self.set_card_state(True)
        m = self.make_msg(r)
        self.company.configure(text=r.get("short_name") or r.get("name"))
        svc = r.get("services") or "послуги не визначені"
        self.meta.configure(text=f"{r.get('name', '')}  ·  {r.get('city', '')}  ·  {svc}  ·  "
                                 f"priority {r.get('priority', '-')}  ·  ★ {r.get('rating') or '-'} "
                                 f"({r.get('reviews') or 0})")
        self.to.insert(0, r["email"])
        self.subject.insert(0, str(m["Subject"]))
        self.body.insert("1.0", m.get_content().rstrip())
        self.subject.configure(state="disabled" if self.is_followup() else "normal")
        self.counter.configure(text=f"Схвалено {len(self.approved)}/{self.limit_value()} · "
                                    f"лист {self.idx + 1} з {len(self.candidates)}")

    def save_edits(self, r: dict) -> None:
        r["email"] = self.to.get().strip()
        body = self.body.get("1.0", "end").rstrip()
        if self.is_followup():
            if body != O.render(O.FOLLOWUP, r):
                r["fu_body"] = body
        else:
            r["subject"], r["body"] = self.subject.get().strip(), body

    def approve(self) -> None:
        r = self.current()
        if not r:
            return
        self.save_edits(r)
        O.write_queue(self.queue_rows)
        self.approved.append(r)
        self.idx += 1
        self.show()

    def later(self) -> None:
        self.idx += 1
        self.show()

    def skip(self) -> None:
        r = self.current()
        if not r:
            return
        if self.is_followup():
            r["followup_at"] = "skipped"
        else:
            r["send"] = "no"
        O.write_queue(self.queue_rows)
        self.app.log(f"⏭ Пропущено назавжди: {r.get('short_name')}")
        self.idx += 1
        self.show()

    def open_site(self) -> None:
        r = self.current()
        if r and r.get("website"):
            webbrowser.open(r["website"])

    # --- надсилання ---

    def send(self) -> None:
        if not self.approved:
            self.app.log("Спершу схвали хоча б один лист")
            return
        if not (O.EMAIL_USER and O.EMAIL_PASS):
            self.app.log("❌ Додай Gmail і пароль застосунку у вкладці «Налаштування»")
            return
        batch, followup, rows = list(self.approved), self.is_followup(), self.queue_rows
        self.stop_flag.clear()
        self.set_card_state(False)
        self.send_btn.configure(state="disabled")

        def job():
            smtp = O.smtp_connect()
            try:
                for i, r in enumerate(batch, 1):
                    if self.stop_flag.is_set():
                        self.app.log("⏹ Зупинено. Решта схвалених листів лишилась у черзі")
                        break
                    msg = self.make_msg_for(r, followup)
                    try:
                        smtp.send_message(msg)
                    except O.smtplib.SMTPServerDisconnected:
                        smtp = O.smtp_connect()
                        smtp.send_message(msg)
                    except O.smtplib.SMTPRecipientsRefused:
                        r["status"] = "bounced"
                        O.write_queue(rows)
                        self.app.log(f"⚠ Адреса не існує: {r['email']}")
                        continue
                    now = datetime.now().isoformat(timespec="minutes")
                    if followup:
                        r.update(status="followed_up", followup_at=now)
                    else:
                        r.update(status="sent", sent_at=now, message_id=msg["Message-ID"])
                    O.write_queue(rows)
                    self.app.log(f"📨 {i}/{len(batch)} → {r.get('short_name')} <{r['email']}>")
                    self.app.post("progress", i / len(batch))
                    if i < len(batch):
                        wait = random.randint(O.DELAY_MIN, O.DELAY_MAX)
                        for left in range(wait, 0, -1):  # пауза, яку можна перервати
                            if self.stop_flag.is_set():
                                break
                            self.app.post("status", f"Наступний лист через {left} с")
                            time.sleep(1)
            finally:
                try:
                    smtp.quit()
                except Exception:
                    pass
            self.app.log("✅ Надсилання завершено")
            self.app.post("call", self.after_send)
        self.app.run_bg("Надсилаю…", job)

    def make_msg_for(self, r: dict, followup: bool):
        if followup:
            subj = r["subject"] if r["subject"].lower().startswith("re:") else f"Re: {r['subject']}"
            return O.build(r["email"], subj, r.get("fu_body") or O.render(O.FOLLOWUP, r), r["message_id"])
        return O.build(r["email"], r["subject"], r["body"])

    def after_send(self) -> None:
        self.send_btn.configure(state="normal")
        self.approved = []
        self.candidates, self.idx = [], 0
        self.show()


# ---------- Telegram ----------

class TelegramTab:
    def __init__(self, parent, app: App):
        self.app = app
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=8)
        ctk.CTkLabel(top, text="Кому написати в Telegram сьогодні. Перевір, що акаунт справді належить "
                               "компанії, скопіюй текст і надішли сам.", text_color="gray70").pack(side="left")
        ctk.CTkButton(top, text="Оновити", width=100, fg_color="gray30", command=self.refresh).pack(side="right")
        self.n = ctk.CTkEntry(top, width=50)
        self.n.insert(0, "5")
        self.n.pack(side="right", padx=6)
        ctk.CTkLabel(top, text="Скільки:").pack(side="right")
        self.list = ctk.CTkScrollableFrame(parent)
        self.list.grid(row=1, column=0, sticky="nsew", padx=8, pady=8)
        self.list.grid_columnconfigure(0, weight=1)
        self.rows: list[dict] = []

    def refresh(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = O.read_csv(O.QUEUE)
        O.ensure_priority(self.rows)
        try:
            n = int(self.n.get())
        except ValueError:
            n = 5
        done_today = [r for r in self.rows if (r.get("tg_status") or "").endswith(today_str())]
        todo = O.by_priority([r for r in self.rows if r.get("telegram") and r["status"] == "pending"
                              and r.get("send", "yes") == "yes"])[:max(0, n - len(done_today))]
        if done_today:
            ctk.CTkLabel(self.list, text=f"✓ Сьогодні вже написав: {len(done_today)}",
                         text_color="#66bb6a").grid(sticky="w", padx=6, pady=4)
        if not todo:
            ctk.CTkLabel(self.list, text="На сьогодні все" if done_today else "Немає компаній з Telegram у черзі",
                         text_color="gray70").grid(sticky="w", padx=6, pady=8)
        for r in todo:
            self._card(r)

    def _card(self, r: dict) -> None:
        card = ctk.CTkFrame(self.list)
        card.grid(sticky="ew", padx=4, pady=6)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=r.get("short_name") or r.get("name"), anchor="w",
                     font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 0))
        ctk.CTkLabel(card, text=f"{r['telegram']}  ·  {r.get('city', '')}  ·  priority {r.get('priority')}",
                     anchor="w", text_color="gray70").grid(row=1, column=0, sticky="ew", padx=12)
        text = ctk.CTkTextbox(card, height=110, wrap="word")
        text.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=6)
        text.insert("1.0", r.get("tg_text", ""))
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=0, column=1, rowspan=2, padx=12, pady=(10, 0))

        def copy():
            self.app.clipboard_clear()
            self.app.clipboard_append(text.get("1.0", "end").strip())
            self.app.log(f"📋 Текст для {r.get('short_name')} скопійовано")

        def mark(status: str, tg_status: str):
            r.update(status=status, tg_status=tg_status)
            if status == "pending":
                r["send"] = "no"
            O.write_queue(self.rows)
            self.app.refresh_all()

        ctk.CTkButton(btns, text="Відкрити", width=90, command=lambda: webbrowser.open(r["telegram"])).pack(side="left", padx=3)
        ctk.CTkButton(btns, text="Копіювати", width=90, fg_color="gray30", command=copy).pack(side="left", padx=3)
        ctk.CTkButton(btns, text="✓ Написав", width=90, fg_color="#2e7d32", hover_color="#1b5e20",
                      command=lambda: mark("telegram", f"sent {today_str()}")).pack(side="left", padx=3)
        ctk.CTkButton(btns, text="Не те", width=70, fg_color="#8e2b2b", hover_color="#6d1f1f",
                      command=lambda: mark("pending", f"wrong {today_str()}")).pack(side="left", padx=3)


# ---------- Відповіді ----------

class RepliesTab:
    def __init__(self, parent, app: App):
        self.app = app
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=8)
        ctk.CTkButton(top, text="📥  Перевірити відповіді", width=200, command=self.check).pack(side="left")
        ctk.CTkLabel(top, text="Шукає у вхідних Gmail листи від компаній, яким ти писав",
                     text_color="gray70").pack(side="left", padx=12)
        self.tiles = ctk.CTkFrame(parent, fg_color="transparent")
        self.tiles.grid(row=1, column=0, sticky="ew", padx=4, pady=10)
        self.replied = ctk.CTkScrollableFrame(parent, label_text="Відповіли: відповідай їм вручну з пошти")
        self.replied.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 8))

    def refresh(self) -> None:
        rows = O.read_csv(O.QUEUE)
        st = Counter(r.get("status") for r in rows)
        for w in self.tiles.winfo_children():
            w.destroy()
        contacted = sum(st.get(k, 0) for k in ("sent", "followed_up", "replied", "telegram"))
        tiles = [("Всього компаній", len(rows)), ("Зв'язались", contacted)]
        tiles += [(STATUS_LABELS[k], st.get(k, 0)) for k in ("pending", "sent", "followed_up", "replied", "telegram")]
        rate = f"{st.get('replied', 0) / max(1, st.get('sent', 0) + st.get('followed_up', 0) + st.get('replied', 0)):.0%}"
        tiles.append(("Відповідей", rate))
        for i, (label, value) in enumerate(tiles):
            t = ctk.CTkFrame(self.tiles)
            t.grid(row=0, column=i, padx=4, sticky="ew")
            self.tiles.grid_columnconfigure(i, weight=1)
            ctk.CTkLabel(t, text=str(value), font=ctk.CTkFont(size=24, weight="bold")).pack(padx=10, pady=(10, 0))
            ctk.CTkLabel(t, text=label, text_color="gray70").pack(padx=10, pady=(0, 10))

        for w in self.replied.winfo_children():
            w.destroy()
        for r in sorted((r for r in rows if r.get("status") == "replied"),
                        key=lambda r: r.get("replied_at", ""), reverse=True):
            line = ctk.CTkFrame(self.replied, fg_color="transparent")
            line.pack(fill="x", pady=2)
            ctk.CTkLabel(line, text=f"💬 {r.get('short_name')}", width=260, anchor="w",
                         font=ctk.CTkFont(weight="bold")).pack(side="left")
            ctk.CTkLabel(line, text=f"{r['email']}  ·  написав {r.get('sent_at', '')[:10]}  ·  "
                                    f"відповіли {r.get('replied_at', '')[:10]}", anchor="w").pack(side="left")

    def check(self) -> None:
        def job():
            names = O.cmd_check(None) or []
            self.app.log(f"💬 Нових відповідей: {len(names)}" + ("".join(f"\n   • {n}" for n in names)))
        self.app.run_bg("Перевіряю пошту…", job)


# ---------- Налаштування ----------

class SettingsTab:
    def __init__(self, parent, app: App):
        self.app = app
        frame = ctk.CTkScrollableFrame(parent)
        frame.pack(fill="both", expand=True, padx=8, pady=4)
        frame.grid_columnconfigure(1, weight=1)
        values = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
        self.entries = {}
        for i, (key, label, secret) in enumerate(SETTINGS):
            ctk.CTkLabel(frame, text=label, anchor="w", width=230).grid(row=i, column=0, sticky="w", padx=8, pady=5)
            e = ctk.CTkEntry(frame, show="•" if secret else "")
            e.grid(row=i, column=1, sticky="ew", padx=8, pady=5)
            e.insert(0, values.get(key) or os.getenv(key, ""))
            self.entries[key] = e
        n = len(SETTINGS)
        ctk.CTkLabel(frame, justify="left", anchor="w", text_color="gray70", text=(
            "Пароль застосунку Gmail: myaccount.google.com → Безпека → Двоетапна перевірка → Паролі застосунків.\n"
            "Google Places API key: console.cloud.google.com → Places API (New) → Credentials.\n"
            "Усе зберігається лише локально у файлі .env, який не потрапляє в Git.")
        ).grid(row=n, column=0, columnspan=2, sticky="ew", padx=8, pady=12)
        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.grid(row=n + 1, column=0, columnspan=2, sticky="w", padx=8)
        ctk.CTkButton(btns, text="Зберегти", width=140, command=self.save).pack(side="left")
        self.show_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(btns, text="Показати ключі", variable=self.show_var,
                      command=self.toggle).pack(side="left", padx=16)

    def toggle(self) -> None:
        for key, _, secret in SETTINGS:
            if secret:
                self.entries[key].configure(show="" if self.show_var.get() else "•")

    def save(self) -> None:
        save_env({k: e.get().strip() for k, e in self.entries.items()})
        reload_config()
        self.app.log("💾 Налаштування збережено")

    def refresh(self) -> None:
        pass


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

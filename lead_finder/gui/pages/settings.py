"""Налаштування: ключі, пошта, підпис (.env)."""

import imaplib
import os

import customtkinter as ctk
from dotenv import dotenv_values

from lead_finder import paths
from lead_finder.gui.state import QUEUE_LOCK
from lead_finder.gui.theme import CARD_2, MUTED, OK_TEXT, WARN_TEXT
from lead_finder.gui.utils import REQUIRED, save_env
from lead_finder.gui.widgets import Page, button, card
from lead_finder.outreach import config, mailer, prepare, templates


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
        ("SENDER_NAME_EN", "Ім'я латиницею", False,
         "Для листів англійською. Порожнє = транслітерація імені вище (Назар Шубеляк → Nazar Shubeliak)"),
        ("PORTFOLIO_EN", "Портфоліо англійською", False, "Для листів англійською. Порожнє = як вище"),
    ]),
    ("Надсилання", "Випадкова пауза між листами, щоб пошта не потрапила в спам.", [
        ("DELAY_MIN", "Пауза від, секунд", False, "За замовчуванням 60"),
        ("DELAY_MAX", "Пауза до, секунд", False, "За замовчуванням 180"),
    ]),
    ("Звіти в Telegram (необов'язково)", "Лише для щоденного запуску з термінала (scripts/run.sh).", [
        ("TG_BOT_TOKEN", "Токен бота", True, ""),
        ("TG_CHAT_ID", "Chat ID", False, ""),
    ]),
    ("Сервери пошти", "Для Gmail нічого міняти не треба.", [
        ("SMTP_HOST", "SMTP сервер", False, "smtp.gmail.com"),
        ("SMTP_PORT", "SMTP порт", False, "465"),
        ("IMAP_HOST", "IMAP сервер", False, "imap.gmail.com"),
    ]),
]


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
        values = dotenv_values(paths.ENV_FILE) if paths.ENV_FILE.exists() else {}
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
        old_signature = {lang: templates.signature(lang) for lang in templates.LANGS}
        save_env({k: v or None for k, v in values.items()})  # порожнє поле прибираємо з .env
        config.reload()
        self.dirty_lbl.configure(text="")
        msg = "Налаштування збережено"
        if self.app.pages["letters"].sending:
            msg += ". Складені листи не оновлювались, бо зараз надсилаються листи"
        else:
            try:
                with QUEUE_LOCK:
                    updated, kept = prepare.update_signature(old_signature)
            except PermissionError as e:
                self.app.notify(f"Налаштування збережено, але не вдалося оновити листи: файл відкритий "
                                f"в іншій програмі (Excel?): {e.filename}", "error")
                updated, kept = 0, 0
            else:
                if updated:
                    msg += f". Підпис оновлено в складених листах: {updated}"
                    letters = self.app.pages["letters"]  # схвалені листи мали старий текст: переглянь їх ще раз
                    letters.history, letters.approved = [], []
                if kept:
                    msg += f" (ще {kept} ти редагував вручну, їх не чіпав)"
        self.app.notify(msg, "ok")
        self.app.refresh_all()

    def test_mail(self) -> None:
        self.save()
        if not (config.EMAIL_USER and config.EMAIL_PASS):
            self.app.notify("Заповни Gmail-адресу і пароль застосунку", "warn")
            return

        def job():
            s = mailer.smtp_connect()
            s.quit()
            imap = imaplib.IMAP4_SSL(config.IMAP_HOST)
            imap.login(config.EMAIL_USER, config.EMAIL_PASS)
            imap.logout()
            self.app.notify("Пошта працює: надсилання і вхідні доступні", "ok")
        self.app.run_bg("Перевіряю підключення до пошти", job)

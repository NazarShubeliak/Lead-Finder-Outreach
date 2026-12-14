"""Відповіді: перевірка вхідних."""

import webbrowser
from collections import Counter
from urllib.parse import quote

import customtkinter as ctk

from lead_finder.gui.state import read_all_queues
from lead_finder.gui.theme import MUTED
from lead_finder.gui.widgets import Page, button, card, tiles
from lead_finder.outreach import config, mailer


class RepliesPage(Page):
    title = "Відповіді"
    subtitle = ("Шукає у вхідних Gmail листи від компаній, яким ти писав, з усіх баз. "
                "Відповідай їм зі своєї пошти.")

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
        rows = read_all_queues()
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
            ctk.CTkLabel(c, text=f"{r['email']}  ·  база «{r['_base']}»  ·  написали {r.get('sent_at', '')[:10]}  ·  "
                                 f"відповіли {r.get('replied_at', '')[:10]}", anchor="w", text_color=MUTED).grid(
                row=1, column=0, sticky="ew", padx=16, pady=(0, 10))
            url = f"https://mail.google.com/mail/u/0/#search/{quote('from:' + r['email'])}"
            button(c, "Відкрити в Gmail ↗", lambda u=url: webbrowser.open(u), "secondary", width=160).grid(
                row=0, column=1, rowspan=2, padx=16)

    def check(self) -> None:
        if not (config.EMAIL_USER and config.EMAIL_PASS):
            self.app.notify("Додай Gmail і пароль застосунку в «Налаштуваннях»", "warn")
            self.app.show_page("settings")
            return

        def job():
            names = mailer.check_replies() or []
            if names:
                self.app.notify(f"Нових відповідей: {len(names)} — " + ", ".join(names), "ok")
            else:
                self.app.notify("Нових відповідей немає")
        self.app.run_bg("Перевіряю пошту", job)

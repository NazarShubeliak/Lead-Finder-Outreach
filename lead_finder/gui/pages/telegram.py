"""Telegram: кому написати вручну сьогодні, з готовим текстом."""

import os
import webbrowser

import customtkinter as ctk

from lead_finder.gui.state import read_queue, save_row, tg_done_today, tg_pool, today_str
from lead_finder.gui.theme import CARD_2, MUTED, OK_TEXT, TEXT
from lead_finder.gui.utils import int_of, save_env
from lead_finder.gui.widgets import Page, button, card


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
        self.rows = read_queue(self.app.base)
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

"""Огляд: що зробити сьогодні, воронка."""

import customtkinter as ctk

from lead_finder.gui.pages.letters import LettersPage
from lead_finder.gui.theme import GREEN, MUTED, TEXT, WARN_TEXT
from lead_finder.gui.utils import missing_settings, plural
from lead_finder.gui.widgets import Page, button, card, tiles
from lead_finder.outreach import config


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
        self.subtitle_lbl.configure(text=f"Що зробити сьогодні в базі «{app.base}». Виконуй кроки згори вниз. "
                                         "Базу можна змінити в меню ліворуч.")
        letters: LettersPage = app.pages["letters"]
        remaining = letters.remaining_today()
        tasks = []  # (зроблено?, заголовок, пояснення, кнопка, дія)
        waiting = s["waiting_all"]  # відповіді перевіряються одразу для всіх баз
        if waiting:
            tasks.append((False, "Перевірити відповіді",
                          f"{plural(waiting, 'компанія чекає', 'компанії чекають', 'компаній чекають')} на відповідь. "
                          "Подивись, чи хтось відписав.",
                          "Перевірити пошту", app.pages["replies"].check))
        if s["followup"]:
            tasks.append((False, "Надіслати нагадування",
                          f"{plural(s['followup'], 'компанія мовчить', 'компанії мовчать', 'компаній мовчать')} "
                          f"{config.FOLLOWUP_DAYS}+ дні після листа.",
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

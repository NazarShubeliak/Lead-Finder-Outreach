"""Листи: перегляд, редагування й надсилання листів і нагадувань."""

import os
import random
import smtplib
import threading
import time
import webbrowser
from datetime import datetime
from tkinter import messagebox

import customtkinter as ctk

from lead_finder.gui import APP_TITLE
from lead_finder.gui.state import followup_candidates, new_letter_candidates, read_queue, save_row
from lead_finder.gui.theme import CARD_2, MUTED, NAV_HOVER
from lead_finder.gui.utils import int_of, plural, save_env
from lead_finder.gui.widgets import Page, button, card
from lead_finder.outreach import config, mailer, templates


class LettersPage(Page):
    title = "Листи"
    subtitle = "Перевір кожен лист, за потреби виправ і схвали. Схвалені листи надсилаються з паузами."

    def describe(self) -> str:
        return (f"База «{self.app.base}» (перемикається в меню ліворуч). Перевір кожен лист, за потреби виправ "
                "і схвали.\nСхвалені листи надсилаються з паузами. Денний ліміт спільний для всіх баз.")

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
        self.subtitle_lbl.configure(text=self.describe())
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
        self.queue_rows = read_queue(self.app.base)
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
            return mailer.build(r["email"], subj, r.get("fu_body") or templates.render_key("FOLLOWUP", r),
                                r["message_id"], lang=templates.lang_of(r))
        return mailer.build(r["email"], r["subject"], r["body"], lang=templates.lang_of(r))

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
                                f"Нагадування з'являються тут через {config.FOLLOWUP_DAYS} дні після листа, "
                                "якщо компанія не відповіла. Надсилається в тому ж ланцюжку листів.")
            elif not self.candidates and s["unprepared"]:
                self.show_empty("Черга листів порожня",
                                f"У базі {plural(s['unprepared'], 'нова компанія', 'нові компанії', 'нових компаній')} "
                                "без листа. Програма складе персональні листи за кілька хвилин.",
                                "Скласти листи", self.prepare)
            elif not self.candidates:
                self.show_empty("Черга листів порожня",
                                f"Усім компаніям з бази «{self.app.base}» вже написали. Знайди нові "
                                "або перемкнись на іншу базу в меню ліворуч.",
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
        parts = [r.get("name", ""), ", ".join(p for p in (r.get("city"), r.get("country")) if p),
                 "лист англійською" if templates.lang_of(r) == "en" else "",
                 r.get("services") or "послуги не визначені",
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
            mins = round((n - 1) * (config.DELAY_MIN + config.DELAY_MAX) / 2 / 60)
            self.send_hint.configure(text=f"З {config.EMAIL_USER or '— (пошту не налаштовано)'}. "
                                          f"Пауза між листами {config.DELAY_MIN}–{config.DELAY_MAX} с"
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
            if body != templates.render_key("FOLLOWUP", r).rstrip():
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
        base = self.app.base

        def job():
            self.app.run_script(["-m", "lead_finder.outreach", "prepare", "--base", base])
            self.app.notify(f"Листи бази «{base}» складено", "ok")
        self.app.run_bg("Складаю листи (визначаю послуги на сайтах, кілька хвилин)", job)

    # --- надсилання ---

    def send(self) -> None:
        if not self.approved:
            return
        if not (config.EMAIL_USER and config.EMAIL_PASS):
            self.app.notify("Додай Gmail і пароль застосунку в «Налаштуваннях»", "warn")
            self.app.show_page("settings")
            return
        if self.app.busy:
            self.app.notify("Зачекай, поки завершиться попередня операція", "warn")
            return
        n = len(self.approved)
        what = (plural(n, "нагадування", "нагадування", "нагадувань") if self.is_followup()
                else plural(n, "лист", "листи", "листів"))
        if not messagebox.askyesno(APP_TITLE, f"Надіслати {what} з бази «{self.app.base}» "
                                              f"з {config.EMAIL_USER}?\n\n"
                                              f"Між листами буде пауза {config.DELAY_MIN}–{config.DELAY_MAX} с. "
                                              "Надсилання можна зупинити."):
            return
        batch, followup = list(self.approved), self.is_followup()
        self.stop_flag.clear()

        def mark(r, sign):
            r["_sent"] = sign
            self.app.post("call", self.update_side)

        def job():
            smtp = mailer.smtp_connect()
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
                    except smtplib.SMTPServerDisconnected:
                        smtp = mailer.smtp_connect()
                        smtp.send_message(msg)
                    except smtplib.SMTPRecipientsRefused:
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
                        wait = random.randint(config.DELAY_MIN, config.DELAY_MAX)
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

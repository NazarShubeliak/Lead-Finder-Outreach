"""Шаблони листа, нагадування й Telegram-повідомлення з живим переглядом."""

import re
from tkinter import messagebox

import customtkinter as ctk

from lead_finder import paths
from lead_finder.gui import APP_TITLE
from lead_finder.gui.state import QUEUE_LOCK, read_all_queues
from lead_finder.gui.theme import ACCENT_TEXT, CARD_2, ERR_TEXT, MUTED, SECONDARY, SECONDARY_HOVER, WARN_TEXT
from lead_finder.gui.utils import plural
from lead_finder.gui.widgets import Page, button, card
from lead_finder.outreach import config, store, templates


TEMPLATE_TABS = {  # вкладка -> (шаблон тексту, шаблон теми, пояснення)
    "Лист": ("BODY", "SUBJECT", "Перший лист компанії. Складається для кожної компанії кнопкою «Скласти листи»."),
    "Нагадування": ("FOLLOWUP", None, f"Надсилається через {config.FOLLOWUP_DAYS} дні без відповіді, у тому ж ланцюжку "
                                      "листів, з темою «Re: …» першого листа."),
    "Telegram": ("TG_TEXT", None, "Текст для повідомлення в Telegram, яке ти надсилаєш вручну."),
}
QUEUE_FIELD = {"SUBJECT": "subject", "BODY": "body", "TG_TEXT": "tg_text"}  # нагадування складається при надсиланні
SAMPLE_ROWS = {  # приклад для перегляду, якщо в черзі немає компаній цією мовою
    "uk": {"short_name": "Orbit SMM", "city": "Львів", "services": "контекстну рекламу, SMM", "lang": "uk"},
    "en": {"short_name": "Orbit Media", "city": "Manchester", "services": "контекстну рекламу, SMM", "lang": "en"},
}


def copy_templates(src: dict) -> dict:
    return {lang: dict(texts) for lang, texts in src.items()}


class TemplatesPage(Page):
    title = "Шаблони"
    subtitle = ("Тексти листів і повідомлень. Змінні у фігурних дужках замінюються даними кожної компанії.\n"
                "Українським компаніям іде українська версія, компаніям з інших країн — англійська.")

    def build(self, body) -> None:
        app = self.app
        self.drafts = copy_templates(templates.CURRENT)
        self.lang = "uk"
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
        self.langs = ctk.CTkSegmentedButton(bar, values=list(templates.LANGS.values()), command=self.switch_lang,
                                            height=34)
        self.langs.set(templates.LANGS[self.lang])
        self.langs.pack(side="left", padx=(10, 0))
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
        for i, (var, desc) in enumerate(templates.TEMPLATE_VARS.items()):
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
        self.drafts[self.lang][body_key] = self.body_box.get("1.0", "end-1c")
        if subj_key:
            self.drafts[self.lang][subj_key] = self.subject.get()

    def load_tab(self) -> None:
        body_key, subj_key = self.keys()
        self.tab_hint.configure(text=TEMPLATE_TABS[self.tab][2])
        if subj_key:
            self.subject_lbl.grid()
            self.subject.grid()
            self.subject.delete(0, "end")
            self.subject.insert(0, self.drafts[self.lang][subj_key])
        else:
            self.subject_lbl.grid_remove()
            self.subject.grid_remove()
        self.body_box.delete("1.0", "end")
        self.body_box.insert("1.0", self.drafts[self.lang][body_key])
        self.body_box.edit_reset()
        self.changed(now=True)

    def switch(self, value: str) -> None:
        self.store_current()
        self.tab = value
        self.load_tab()

    def switch_lang(self, value: str) -> None:
        self.store_current()
        self.lang = next(code for code, name in templates.LANGS.items() if name == value)
        self.sample_idx = 0
        self.load_tab()
        self.refresh()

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
            tag = "var" if m.group(1) in templates.TEMPLATE_VARS else "bad"
            tb.tag_add(tag, f"1.0+{m.start()}c", f"1.0+{m.end()}c")

    def errors(self) -> dict[tuple[str, str], str]:
        names = {"SUBJECT": "Тема листа", "BODY": "Лист", "FOLLOWUP": "Нагадування", "TG_TEXT": "Telegram"}
        out = {}
        for lang, texts in self.drafts.items():
            for k in templates.TEMPLATE_KEYS:
                label = f"{names[k]} ({templates.LANGS[lang]})"
                if not texts[k].strip():
                    out[(lang, k)] = f"{label}: текст порожній"
                elif err := templates.check_template(texts[k]):
                    out[(lang, k)] = f"{label}: {err}"
        return out

    def dirty(self) -> bool:
        return self.drafts != templates.CURRENT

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
        mine = {(self.lang, subj_key), (self.lang, body_key)}
        here = [e for k, e in errs.items() if k in mine]
        other = [e for k, e in errs.items() if k not in mine]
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
        rows = [r for r in read_all_queues() if r.get("status") == "pending" and r.get("email")
                and templates.lang_of(r) == self.lang]
        self.samples = store.by_priority(rows)[:30] or [SAMPLE_ROWS[self.lang]]
        self.sample_idx %= len(self.samples)
        self.changed(now=True)

    def next_sample(self) -> None:
        if self.samples:
            self.sample_idx = (self.sample_idx + 1) % len(self.samples)
            self.changed(now=True)

    def render_preview(self, errs: dict) -> None:
        r = self.samples[self.sample_idx] if self.samples else SAMPLE_ROWS[self.lang]
        demo = " (приклад)" if r is SAMPLE_ROWS[self.lang] else ""
        self.sample_lbl.configure(text=f"{r['short_name']} · {r.get('city') or 'місто невідоме'} · "
                                       f"{r.get('services') or 'послуги не визначені'}{demo}")
        body_key, subj_key = self.keys()
        subject_tpl = self.drafts[self.lang]["SUBJECT"]

        def safe(tpl: str) -> str:
            try:
                return templates.render(tpl, r)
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
        self.preview.insert("1.0", safe(self.drafts[self.lang][body_key]))
        self.preview.configure(state="disabled")

    # --- збереження ---

    def revert(self) -> None:
        self.drafts = copy_templates(templates.CURRENT)
        self.load_tab()

    def reset_default(self) -> None:
        body_key, subj_key = self.keys()
        for k in (body_key, subj_key):
            if k:
                self.drafts[self.lang][k] = templates.DEFAULT_TEMPLATES[self.lang][k]
        self.load_tab()
        self.app.notify("Повернуто стандартний текст. Натисни «Зберегти шаблони», щоб застосувати")

    def save(self) -> None:
        self.store_current()
        errs = self.errors()
        if errs:
            self.app.notify(next(iter(errs.values())), "error")
            return
        old = copy_templates(templates.CURRENT)
        try:
            templates.save_templates(self.drafts)
        except OSError as e:
            self.app.notify(f"Не вдалося зберегти {paths.TEMPLATES_FILE}: {e}", "error")
            return
        self.drafts = copy_templates(templates.CURRENT)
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
        changed = [(lang, k) for lang in templates.LANGS for k in QUEUE_FIELD
                   if old[lang][k] != templates.CURRENT[lang][k]]
        if not changed:
            return 0
        with QUEUE_LOCK:
            queues = store.all_queues()  # шаблони спільні, тож оновлюємо черги всіх баз
            plan, edited = [], 0
            for r in (r for rows in queues.values() for r in rows):
                if r.get("status") != "pending":
                    continue
                upd, kept = {}, False
                for lang, k in changed:
                    if lang != templates.lang_of(r):
                        continue
                    f = QUEUE_FIELD[k]
                    try:
                        same = r.get(f, "") == templates.render(old[lang][k], r)
                    except (KeyError, ValueError, IndexError):
                        same = False
                    if same:
                        upd[f] = templates.render(templates.CURRENT[lang][k], r)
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
            touched = {id(r) for r, _ in plan}
            for base, rows in queues.items():
                if not any(id(r) in touched for r in rows):
                    continue
                try:
                    store.write_queue(rows, base)
                except PermissionError:
                    self.app.notify(f"Не вдалося оновити {paths.queue_file(base)}: файл відкритий в іншій "
                                    "програмі (Excel?)", "error")
                    return 0
        return len(plan)

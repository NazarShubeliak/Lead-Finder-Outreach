"""Пошук компаній через Google Places і збір контактів з їхніх сайтів."""

import os
import threading

import customtkinter as ctk

from lead_finder import paths
from lead_finder.gui.theme import CARD_2, MUTED
from lead_finder.gui.utils import open_file, plural
from lead_finder.gui.widgets import Page, button, card, tiles


DEFAULT_QUERIES = ["маркетингова агенція", "digital агенція", "рекламна агенція",
                   "SMM агенція", "агенція контекстної реклами"]
DEFAULT_CITIES = ["Київ", "Львів", "Харків", "Одеса", "Дніпро", "Запоріжжя", "Вінниця",
                  "Івано-Франківськ", "Тернопіль", "Луцьк", "Рівне", "Хмельницький", "Житомир",
                  "Чернівці", "Ужгород", "Полтава", "Черкаси", "Чернігів", "Суми", "Миколаїв"]
# Для інших країн: Google краще знаходить за запитами англійською (або мовою країни)
ENGLISH_QUERIES = ["marketing agency", "digital marketing agency", "advertising agency",
                   "social media agency", "PPC agency"]


class SearchPage(Page):
    title = "Пошук компаній"
    subtitle = ("Знаходить компанії в Google Maps у будь-якій країні і збирає з їхніх сайтів email, телефон "
                "і соцмережі.\nКомпаніям з України лист піде українською, з інших країн — англійською.")

    def build(self, body) -> None:
        app = self.app
        self.stop_flag = threading.Event()
        body.grid_columnconfigure((0, 1), weight=1, uniform="col")
        body.grid_rowconfigure(1, weight=1)

        target = ctk.CTkFrame(body, fg_color="transparent")
        target.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(target, text="Зберегти в базу:", font=app.font(14, "bold")).pack(side="left")
        self.target = ctk.CTkComboBox(target, values=paths.list_bases() or [app.base], width=260)
        self.target.set(app.base)
        self.target.pack(side="left", padx=10)
        ctk.CTkLabel(target, text="Вибери наявну або впиши нову назву, напр. leads_from_poland. "
                                  "Листи кожної бази надсилаються окремо.",
                     text_color=MUTED).pack(side="left")

        def column(col: int, title: str, hint: str, default: list[str], preset: tuple[str, list[str]] | None = None):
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

            def fill(values: list[str]):
                box.delete("1.0", "end")
                box.insert("1.0", "\n".join(values))
                self.update_estimate()

            def clear():
                box.delete("1.0", "end")
                self.update_estimate()
            button(links, "Як було", lambda: fill(default), "ghost", width=80, height=26).pack(side="left")
            if preset:
                button(links, preset[0], lambda: fill(preset[1]), "ghost", width=80, height=26).pack(side="left")
            button(links, "Очистити", clear, "ghost", width=80, height=26).pack(side="left")
            return box, count

        self.queries, self.q_count = column(
            0, "Що шукати", "Кожен запит з нового рядка. Для інших країн — англійською.", DEFAULT_QUERIES,
            ("Англійські", ENGLISH_QUERIES))
        self.cities, self.c_count = column(
            1, "Де шукати", "Місто або країна, з нового рядка: «Kraków, Poland», «London», «Germany»",
            DEFAULT_CITIES)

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

        self.base_title = ctk.CTkLabel(body, text="", font=app.font(16, "bold"), anchor="w")
        self.base_title.grid(row=3, column=0, sticky="w", pady=(18, 6))
        button(body, "Відкрити таблицю", lambda: open_file(paths.leads_file(self.app.base)), "ghost",
               width=140).grid(
            row=3, column=1, sticky="e", pady=(18, 6))
        self.base_tiles = ctk.CTkFrame(body, fg_color="transparent")
        self.base_tiles.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.update_estimate()

    def _lines(self, box) -> list[str]:
        return [l.strip() for l in box.get("1.0", "end").splitlines() if l.strip()]

    def update_estimate(self) -> None:
        q, c = self._lines(self.queries), self._lines(self.cities)
        self.q_count.configure(text=plural(len(q), "запит", "запити", "запитів"))
        self.c_count.configure(text=plural(len(c), "місце", "місця", "місць"))
        n = len(q) * len(c)
        pages = (int(self.max_var.get()) + 19) // 20
        self.estimate.configure(
            text=f"{plural(n, 'пошук', 'пошуки', 'пошуків')} ({len(q)} × {len(c)}), "
                 f"до {n * int(self.max_var.get())} компаній, до {n * pages} звернень до Google API.\n"
                 "Компанії, які вже є в базі, пропускаються.")

    def refresh(self) -> None:
        s = self.app.stats
        self.base_title.configure(text=f"База «{self.app.base}»")
        if not self.app.busy:
            self.target.configure(values=paths.list_bases() or [self.app.base])
        tiles(self.base_tiles, [
            ("Усього", s["leads"], "компаній у базі"),
            ("З email", s["leads_email"], "можна надіслати лист"),
            ("З Telegram", s["leads_tg"], "можна написати вручну"),
            ("Без контактів", s["leads_no_contacts"], "на сайті нічого не знайшли"),
            ("Сайт не відкрився", s["leads_unreachable"], "недоступний під час пошуку"),
        ], self.app)

    def on_busy(self, busy: bool) -> None:
        self.search_btn.configure(state="disabled" if busy else "normal")

    def finished(self, base: str) -> None:
        self.stop_btn.grid_remove()
        self.app.refresh_bases()
        if base != self.app.base:
            if self.app.pages["letters"].approved:
                self.app.notify(f"Компанії збережено в базу «{base}». Перемкнись на неї в меню ліворуч, "
                                "коли надішлеш схвалені листи")
            else:
                self.app.set_base(base)

    def start(self) -> None:
        if not os.getenv("GOOGLE_PLACES_KEY"):
            self.app.notify("Спершу додай Google Places API key у «Налаштуваннях»", "warn")
            self.app.show_page("settings")
            return
        queries, cities, mx = self._lines(self.queries), self._lines(self.cities), self.max_var.get()
        if not queries or not cities:
            self.app.notify("Додай хоча б один запит і одне місто чи країну", "warn")
            return
        base = paths.clean_base_name(self.target.get())
        if not base:
            self.app.notify("Впиши назву бази, напр. leads_from_poland", "warn")
            return
        self.target.set(base)
        auto = self.auto_prepare.get()
        self.stop_flag.clear()

        def job():
            total = len(cities)
            for i, city in enumerate(cities, 1):
                if self.stop_flag.is_set():
                    self.app.notify(f"Пошук зупинено після {i - 1} з {total} місць", "warn")
                    break
                self.app.post("status", f"Пошук: {city} ({i}/{total})")
                self.app.post("progress", (i - 1) / total)
                args = ["-m", "lead_finder.leads", "--base", base, "--max", mx]
                for q in queries:
                    args += ["-q", f"{q} {city}"]
                self.app.run_script(args)
            else:
                self.app.post("progress", 1)
                self.app.notify("Пошук завершено", "ok")
            if auto and not self.stop_flag.is_set():
                self.app.post("status", "Складаю листи для нових компаній…")
                self.app.run_script(["-m", "lead_finder.outreach", "prepare", "--base", base])
                self.app.notify(f"Пошук завершено, листи бази «{base}» складено. Далі: розділ «Листи»", "ok")
            self.app.post("call", lambda: self.finished(base))

        if self.app.run_bg("Пошук компаній", job):
            self.stop_btn.grid(row=0, column=3, pady=(14, 4))

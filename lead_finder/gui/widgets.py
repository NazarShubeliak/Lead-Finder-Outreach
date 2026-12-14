"""Базова сторінка і спільні віджети."""

from __future__ import annotations

from typing import TYPE_CHECKING

import customtkinter as ctk

from lead_finder.gui.theme import (
    ACCENT_TEXT, CARD, ERR_TEXT, GREEN, GREEN_HOVER, MUTED, NAV_HOVER, SECONDARY, SECONDARY_HOVER, TEXT
)


if TYPE_CHECKING:
    from lead_finder.gui.app import App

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
        self.subtitle_lbl = ctk.CTkLabel(head, text=self.subtitle, text_color=MUTED, anchor="w", justify="left")
        self.subtitle_lbl.grid(row=1, column=0, sticky="w")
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

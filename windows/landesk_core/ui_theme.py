"""Shared Tkinter theme helpers for the Windows UI."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

BG = "#0B1220"
BG_DEEP = "#070D18"
CARD = "#111C2E"
CARD_ALT = "#16243A"
FIELD = "#0B1626"
BORDER = "#243449"
BORDER_LIGHT = "#334A66"
TEXT = "#E6EEF8"
MUTED = "#8FA3BF"
ACCENT = "#38BDF8"
ACCENT_HOVER = "#7DD3FC"
ACCENT_DARK = "#0284C7"
GREEN = "#22C55E"
GREEN_HOVER = "#4ADE80"
GREEN_DARK = "#15803D"
RED = "#EF4444"
RED_HOVER = "#F87171"
AMBER = "#FBBF24"
BLUE = "#60A5FA"
WHITE = "#FFFFFF"

FONT_FAMILY = "Microsoft YaHei UI"


def init_theme(root: tk.Misc) -> None:
    global FONT_FAMILY
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        families = set()
    for candidate in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Arial"):
        if candidate in families:
            FONT_FAMILY = candidate
            break


def font(size: int = 10, weight: str = "normal") -> tuple:
    return (FONT_FAMILY, size, weight) if weight != "normal" else (FONT_FAMILY, size)


def make_card(parent: tk.Misc, **kwargs) -> tk.Frame:
    return tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1, **kwargs)


def make_label(parent: tk.Misc, text: str = "", size: int = 10, weight: str = "normal", fg: str = TEXT, bg: str = CARD, **kwargs) -> tk.Label:
    return tk.Label(parent, text=text, font=font(size, weight), fg=fg, bg=bg, **kwargs)


def make_entry(parent: tk.Misc, textvariable: tk.StringVar | None = None, width: int = 20, show: str | None = None, **kwargs) -> tk.Entry:
    entry = tk.Entry(
        parent,
        textvariable=textvariable,
        width=width,
        show=show or "",
        bg=FIELD,
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        bd=0,
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACCENT,
        font=font(10),
        disabledbackground="#0A1320",
        disabledforeground=MUTED,
        **kwargs,
    )
    return entry


def make_button(parent: tk.Misc, text: str, command, kind: str = "primary", small: bool = False, **kwargs) -> tk.Button:
    palette = {
        "primary": (ACCENT, "#06121F", ACCENT_HOVER),
        "success": (GREEN, "#052E16", GREEN_HOVER),
        "danger": (RED, WHITE, RED_HOVER),
        "secondary": (CARD_ALT, TEXT, "#223552"),
        "ghost": (CARD, MUTED, "#1B2B42"),
    }
    bg, fg, hover = palette.get(kind, palette["primary"])
    size = 9 if small else 10
    padx = 10 if small else 16
    pady = 5 if small else 9
    button = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        relief="flat",
        bd=0,
        highlightthickness=0,
        padx=padx,
        pady=pady,
        cursor="hand2",
        font=font(size, "bold"),
        disabledforeground="#64748B",
        **kwargs,
    )
    if kwargs.get("state") != "disabled":
        button.bind("<Enter>", lambda _e: button.configure(bg=hover) if str(button["state"]) != "disabled" else None)
        button.bind("<Leave>", lambda _e: button.configure(bg=bg) if str(button["state"]) != "disabled" else None)
    return button


def set_button_enabled(button: tk.Button, enabled: bool, kind: str = "primary") -> None:
    palette = {
        "primary": (ACCENT, "#06121F", ACCENT_HOVER),
        "success": (GREEN, "#052E16", GREEN_HOVER),
        "danger": (RED, WHITE, RED_HOVER),
        "secondary": (CARD_ALT, TEXT, "#223552"),
        "ghost": (CARD, MUTED, "#1B2B42"),
    }
    bg, fg, hover = palette.get(kind, palette["primary"])
    if enabled:
        button.configure(state="normal", bg=bg, fg=fg, cursor="hand2")
        button.bind("<Enter>", lambda _e: button.configure(bg=hover))
        button.bind("<Leave>", lambda _e: button.configure(bg=bg))
    else:
        button.configure(state="disabled", bg="#1A2638", fg="#64748B", cursor="arrow")
        button.bind("<Enter>", lambda _e: None)
        button.bind("<Leave>", lambda _e: None)


def make_pill(parent: tk.Misc, text: str, fg: str = ACCENT, bg: str = "#0E2A3D", **kwargs) -> tk.Label:
    return tk.Label(
        parent,
        text=text,
        font=font(9, "bold"),
        fg=fg,
        bg=bg,
        padx=10,
        pady=4,
        **kwargs,
    )

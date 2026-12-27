"""Shared Tkinter theme helpers for the Windows UI."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

BG = "#F2F2F7"
BG_DEEP = "#0B1220"
CARD = "#FFFFFF"
CARD_ALT = "#EAF3FF"
FIELD = "#F2F2F7"
BORDER = "#E5E5EA"
BORDER_LIGHT = "#D1D1D6"
TEXT = "#1C1C1E"
MUTED = "#8E8E93"
ACCENT = "#0A84FF"
ACCENT_HOVER = "#409CFF"
ACCENT_DARK = "#007AFF"
GREEN = "#34C759"
GREEN_HOVER = "#4CD964"
GREEN_DARK = "#248A3D"
RED = "#FF3B30"
RED_HOVER = "#FF6961"
AMBER = "#FF9500"
BLUE = "#007AFF"
WHITE = "#FFFFFF"
NAVY = "#1C1C1E"
NAVY_2 = "#2C2C2E"
NAVY_3 = "#3A3A3C"
CYAN = "#32ADE6"
PURPLE = "#AF52DE"
PINK = "#FF2D55"
GOLD = "#FFCC00"
SHADOW = "#D9DEE8"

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


class RoundedCard(tk.Frame):
    """iOS-style rounded card with a soft shadow and inset content body."""

    def __init__(self, parent: tk.Misc, accent: str = "", radius: int = 18, bg: str = CARD, **kwargs):
        try:
            parent_bg = parent.cget("bg")
        except Exception:
            parent_bg = BG
        super().__init__(parent, bg=parent_bg, **kwargs)
        self._radius = radius
        self._bg = bg
        self._accent = accent
        self._parent_bg = parent_bg
        self._last_draw_size = None
        self._draw_after = None
        self.canvas = tk.Canvas(self, bg=parent_bg, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window(12, 12, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body)
        self.canvas.bind("<Configure>", self._on_canvas)

    def _schedule_draw(self, delay: int = 24) -> None:
        if self._draw_after is not None:
            try:
                self.after_cancel(self._draw_after)
            except tk.TclError:
                pass
        try:
            self._draw_after = self.after(delay, self._draw)
        except tk.TclError:
            self._draw_after = None

    def _on_body(self, _event=None) -> None:
        try:
            self.canvas.configure(height=self.body.winfo_reqheight() + 24)
            self._schedule_draw()
        except tk.TclError:
            pass

    def _on_canvas(self, event) -> None:
        try:
            self.canvas.itemconfigure(self._window, width=max(1, event.width - 24))
            self._schedule_draw()
        except tk.TclError:
            pass

    def _round_rect(self, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs) -> None:
        r = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        self.canvas.create_polygon(points, smooth=True, splinesteps=24, tags="bg", **kwargs)

    def _draw(self) -> None:
        self._draw_after = None
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w <= 4 or h <= 4:
            return
        if (w, h) == self._last_draw_size:
            return
        self._last_draw_size = (w, h)
        self.canvas.delete("bg")
        self._round_rect(3, 5, w - 3, h - 2, self._radius, fill=SHADOW, outline="")
        self._round_rect(1, 1, w - 3, h - 4, self._radius, fill=self._bg, outline=BORDER)
        if self._accent:
            self._round_rect(20, 0, 68, 4, 2, fill=self._accent, outline="")
        self.canvas.tag_lower("bg")


def make_card(parent: tk.Misc, accent: str = "", **kwargs) -> RoundedCard:
    return RoundedCard(parent, accent=accent, **kwargs)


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
        disabledbackground="#F1F5F9",
        disabledforeground=MUTED,
        **kwargs,
    )
    return entry


def make_button(parent: tk.Misc, text: str, command, kind: str = "primary", small: bool = False, **kwargs) -> tk.Button:
    palette = {
        "primary": (ACCENT, WHITE, ACCENT_HOVER),
        "success": (GREEN, WHITE, GREEN_HOVER),
        "danger": (RED, WHITE, RED_HOVER),
        "secondary": ("#EFF6FF", ACCENT_DARK, "#DBEAFE"),
        "ghost": (CARD, MUTED, "#F1F5F9"),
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
        "primary": (ACCENT, WHITE, ACCENT_HOVER),
        "success": (GREEN, WHITE, GREEN_HOVER),
        "danger": (RED, WHITE, RED_HOVER),
        "secondary": ("#EFF6FF", ACCENT_DARK, "#DBEAFE"),
        "ghost": (CARD, MUTED, "#F1F5F9"),
    }
    bg, fg, hover = palette.get(kind, palette["primary"])
    if enabled:
        button.configure(state="normal", bg=bg, fg=fg, cursor="hand2")
        button.bind("<Enter>", lambda _e: button.configure(bg=hover))
        button.bind("<Leave>", lambda _e: button.configure(bg=bg))
    else:
        button.configure(state="disabled", bg="#E2E8F0", fg="#94A3B8", cursor="arrow")
        button.bind("<Enter>", lambda _e: None)
        button.bind("<Leave>", lambda _e: None)


def make_pill(parent: tk.Misc, text: str, fg: str = ACCENT, bg: str = "#DBEAFE", **kwargs) -> tk.Label:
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


def make_option(parent: tk.Misc, variable: tk.StringVar, values, command=None, width: int = 18, **kwargs) -> tk.OptionMenu:
    menu = tk.OptionMenu(parent, variable, *values, command=command)
    menu.configure(
        bg=FIELD,
        fg=TEXT,
        activebackground=CARD_ALT,
        activeforeground=TEXT,
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACCENT,
        relief="flat",
        bd=0,
        font=font(9),
        width=width,
        cursor="hand2",
        **kwargs,
    )
    menu["menu"].configure(
        bg=FIELD,
        fg=TEXT,
        activebackground=ACCENT_DARK,
        activeforeground=WHITE,
        font=font(9),
    )
    return menu


class ToggleSwitch(tk.Canvas):
    """A visual on/off switch bound to a BooleanVar."""

    def __init__(self, parent: tk.Misc, variable: tk.BooleanVar, command=None, bg: str = CARD, width: int = 62, height: int = 28, **kwargs):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2", **kwargs)
        self.variable = variable
        self.command = command
        self._width = width
        self._height = height
        self._trace_id = variable.trace_add("write", lambda *_: self._redraw())
        self.bind("<Button-1>", self._toggle)
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _event=None) -> None:
        try:
            self.variable.trace_remove("write", self._trace_id)
        except Exception:
            pass

    def _toggle(self, _event=None) -> None:
        self.variable.set(not bool(self.variable.get()))
        if self.command is not None:
            try:
                self.command()
            except Exception:
                pass

    def _redraw(self) -> None:
        try:
            self.delete("all")
        except tk.TclError:
            return
        on = bool(self.variable.get())
        w, h = self._width, self._height
        pad = 2
        r = (h - pad * 2) // 2
        track = GREEN if on else "#CBD5E1"
        self.create_oval(pad, pad, pad + r * 2, h - pad, fill=track, outline=track)
        self.create_oval(w - pad - r * 2, pad, w - pad, h - pad, fill=track, outline=track)
        self.create_rectangle(pad + r, pad, w - pad - r, h - pad, fill=track, outline=track)
        knob = h - pad * 2 - 4
        kx = (w - pad - 2 - knob) if on else (pad + 2)
        self.create_oval(kx, pad + 2, kx + knob, pad + 2 + knob, fill=WHITE, outline="#CBD5E1")
        label = "开" if on else "关"
        tx = (pad + r + 2) if on else (w - pad - r - 2)
        self.create_text(tx, h // 2, text=label, fill=WHITE if on else "#334155", font=font(8, "bold"))


class ScrollableFrame(tk.Frame):
    """A vertically scrollable container; put content in .body."""

    def __init__(self, parent: tk.Misc, bg: str = CARD, **kwargs):
        super().__init__(parent, bg=bg, **kwargs)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self._scrollbar_visible = True
        self.body = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

    def _update_scrollbar(self) -> None:
        try:
            need = self.body.winfo_reqheight() > self.canvas.winfo_height() + 1
        except tk.TclError:
            return
        if need and not self._scrollbar_visible:
            self.scrollbar.pack(side="right", fill="y", before=self.canvas)
            self._scrollbar_visible = True
        elif not need and self._scrollbar_visible:
            self.scrollbar.pack_forget()
            self._scrollbar_visible = False

    def _on_body_configure(self, _event=None) -> None:
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except tk.TclError:
            pass
        self._update_scrollbar()

    def _on_canvas_configure(self, event) -> None:
        try:
            self.canvas.itemconfigure(self._window, width=event.width)
        except tk.TclError:
            pass
        self._update_scrollbar()

    def _on_mousewheel(self, event) -> None:
        try:
            widget = self.winfo_containing(self.winfo_pointerx(), self.winfo_pointery())
            if widget is None:
                return
            if not str(widget).startswith(str(self)):
                return
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except Exception:
            pass

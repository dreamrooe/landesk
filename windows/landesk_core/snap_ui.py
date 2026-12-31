"""Translucent snap preview overlay shared by the main and viewer windows."""

from __future__ import annotations

import tkinter as tk
from typing import Optional, Sequence

SNAP_PREVIEW_COLOR = "#0078D7"
SNAP_PREVIEW_ALPHA = 0.38


class SnapPreview:
    """Borderless topmost translucent rectangle used while dragging."""

    def __init__(self, master: tk.Misc):
        self._master = master
        self._win: Optional[tk.Toplevel] = None
        self._rect: Optional[tuple[int, int, int, int]] = None

    def _ensure(self) -> Optional[tk.Toplevel]:
        if self._win is not None:
            try:
                if self._win.winfo_exists():
                    return self._win
            except tk.TclError:
                pass
            self._win = None
        try:
            win = tk.Toplevel(self._master)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=SNAP_PREVIEW_COLOR, bd=0, highlightthickness=0)
            try:
                win.attributes("-topmost", True)
                win.attributes("-alpha", SNAP_PREVIEW_ALPHA)
            except tk.TclError:
                pass
            self._win = win
        except tk.TclError:
            self._win = None
        return self._win

    def show(self, rect: Sequence[int]) -> None:
        x, y, w, h = (int(v) for v in rect)
        if w <= 0 or h <= 0:
            self.hide()
            return
        self._rect = (x, y, w, h)
        win = self._ensure()
        if win is None:
            return
        try:
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.deiconify()
            try:
                win.lift()
            except tk.TclError:
                pass
        except tk.TclError:
            pass

    def hide(self) -> None:
        self._rect = None
        win = self._win
        if win is None:
            return
        try:
            if win.winfo_exists():
                win.withdraw()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self._rect = None
        win = self._win
        self._win = None
        if win is None:
            return
        try:
            win.destroy()
        except tk.TclError:
            pass

    @property
    def visible(self) -> bool:
        return self._rect is not None

    @property
    def rect(self) -> Optional[tuple[int, int, int, int]]:
        return self._rect

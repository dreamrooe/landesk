"""A topmost Tk target window used to verify Android remote input end-to-end."""

import json
import tempfile
import time
import tkinter as tk
from pathlib import Path

OUT = Path(tempfile.gettempdir()) / "landesk_test"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    root = tk.Tk()
    root.title("LanDesk Android Test Target")
    root.geometry("760x420+520+360")
    root.attributes("-topmost", True)
    root.configure(bg="#102030")
    state = {"clicks": 0, "right_clicks": 0, "entry": "", "combo": 0, "drag": 0}

    def save():
        (OUT / "target_state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    label = tk.Label(root, text="Android remote input target", font=("Segoe UI", 16, "bold"), fg="#E6EEF8", bg="#102030")
    label.pack(pady=(18, 8))
    btn = tk.Button(root, text="CLICK TARGET", font=("Segoe UI", 18, "bold"), bg="#38BDF8", fg="#06121F", relief="flat")
    btn.place(x=80, y=80, width=420, height=100)

    def on_click():
        state["clicks"] += 1
        btn.configure(text=f"CLICKED {state['clicks']}")
        save()

    btn.configure(command=on_click)
    btn.bind("<Button-3>", lambda e: (state.__setitem__("right_clicks", state["right_clicks"] + 1), save()))

    entry = tk.Entry(root, font=("Segoe UI", 16))
    entry.place(x=80, y=250, width=520, height=56)
    entry_var = tk.StringVar()
    entry.configure(textvariable=entry_var)

    def on_entry(*_args):
        state["entry"] = entry_var.get()
        save()

    entry_var.trace_add("write", on_entry)
    root.bind("<Control-a>", lambda e: (state.__setitem__("combo", state["combo"] + 1), save()))

    drag_canvas = tk.Canvas(root, bg="#1E3A5A", highlightthickness=1, highlightbackground="#38BDF8")
    drag_canvas.place(x=80, y=330, width=520, height=60)
    drag_canvas.create_text(260, 30, text="DRAG AREA", fill="#E6EEF8", font=("Segoe UI", 12, "bold"))

    def on_drag(_event):
        state["drag"] += 1
        save()

    drag_canvas.bind("<B1-Motion>", on_drag)

    root.update()
    root.lift()
    root.focus_force()
    root.update()
    time.sleep(0.2)
    root.update()
    info = {
        "window": [root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()],
        "button": [btn.winfo_rootx() + btn.winfo_width() // 2, btn.winfo_rooty() + btn.winfo_height() // 2],
        "entry": [entry.winfo_rootx() + entry.winfo_width() // 2, entry.winfo_rooty() + entry.winfo_height() // 2],
    }
    (OUT / "target_info.json").write_text(json.dumps(info), encoding="utf-8")
    save()
    root.after(180000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()

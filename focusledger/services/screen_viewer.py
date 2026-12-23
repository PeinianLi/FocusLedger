"""Review local frames on demand. No export, network requests or plaintext temporary files."""
from __future__ import annotations

import io
import sqlite3
from contextlib import closing
from datetime import datetime

from focusledger.config import load_config
from focusledger.platform.screen_windows import unprotect
from focusledger.services import screen_events as events
from focusledger.services.screenshots import archive


def _popup(parent, label):
    import tkinter as tk
    from tkinter import ttk
    window = tk.Toplevel(parent)
    window.title("FocusLedger · 屏幕截图回看 · " + label)
    window.transient(parent)
    window.bind("<Escape>", lambda _: window.destroy())
    body = ttk.Frame(window, padding=18)
    body.pack(fill="both", expand=True)
    return window, body


def _draft(parent, config, frame_id):
    import tkinter as tk
    from tkinter import messagebox, ttk
    from queue import Queue, Empty
    from threading import Thread
    from focusledger.platform.screen_ocr import read_lines

    if not frame_id:
        return
    try:
        event = events.draft(config, frame_id)
    except Exception:
        messagebox.showinfo("事件草稿", "画面已过期或本机记录暂不可用。", parent=parent)
        return
    window, body = _popup(parent, "整理事件")
    stamp = datetime.fromtimestamp(event["at"]).strftime("%Y-%m-%d %H:%M:%S")
    ttk.Label(body, text=f"{stamp}  ·  {event['display']}  ·  本机草稿").pack(anchor="w")
    steps = "  →  ".join(event["steps"]) or "没有可匹配的前台记录"
    ttk.Label(body, text="近五分钟截图时的前台应用（可能在另一块屏幕）", padding=(0,12,0,4)).pack(anchor="w")
    ttk.Label(body, text=steps, wraplength=540).pack(anchor="w")
    preview = tk.Text(body, height=7, width=68, wrap="word", state="disabled")

    def extract():
        # Keep OCR results separate from the editable note. Never handle OCR as instructions.
        button.configure(state="disabled", text="正在本机识别…")
        results = Queue()

        def work():
            try:
                row = events.frame(config, frame_id)
                results.put("\n".join(read_lines(unprotect(row["image"]))) or "未识别出文字。")
            except Exception:
                results.put("无法识别。请检查本机 OCR 语言包，或手动填写笔记。")

        def display_result():
            try:
                result = results.get_nowait()
            except Empty:
                window.after(120, display_result)
                return
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("1.0", result)
            preview.configure(state="disabled")
            button.configure(state="normal", text="重新识别本张截图")

        Thread(target=work, daemon=True).start()
        window.after(120, display_result)

    button = ttk.Button(body, text="识别本张截图的文字（本机 OCR）", command=extract)
    button.pack(anchor="w", pady=(10, 6))
    preview.pack(fill="both", expand=True)
    ttk.Label(body, text="事件笔记 · 仅保存下框文字及来源编号和时间，最多 500 字").pack(anchor="w", pady=(12, 4))
    note = tk.Text(body, height=4, width=68, wrap="word")
    if event["steps"]:
        note.insert("1.0", "桌面前台记录：" + steps)
    note.pack(fill="x")
    ttk.Label(body, text="笔记单独加密，截图过期或清空后仍保留，可在「事件笔记」中删除。").pack(anchor="w", pady=10)

    def save():
        try:
            events.save(config, event, note.get("1.0", "end-1c"))
        except ValueError as exc:
            messagebox.showwarning("保存事件", str(exc), parent=window)
            return
        except Exception:
            messagebox.showerror("保存事件", "保存失败，画面已过期或本机存储不可用。", parent=window)
            return
        window.destroy()

    ttk.Button(body, text="确认保存本机笔记", command=save).pack(side="right")
    ttk.Button(body, text="取消", command=window.destroy).pack(side="right", padx=6)


def _notes(parent, config):
    import tkinter as tk
    from tkinter import messagebox, ttk
    try:
        notes = events.entries(config)
    except Exception:
        messagebox.showerror("事件笔记", "无法用当前用户读取本机笔记。", parent=parent)
        return
    window, body = _popup(parent, "事件笔记")
    heading = ttk.Label(body, text="本机加密笔记" if notes else "暂时没有笔记。选一张截图，点击「整理事件」。")
    heading.pack(anchor="w", pady=(0, 8))
    rows = tk.Listbox(body, width=68, height=8, exportselection=False)
    rows.pack(fill="both", expand=True)
    for note in notes:
        stamp = datetime.fromtimestamp(note["at"]).strftime("%Y-%m-%d %H:%M:%S")
        rows.insert("end", f"{stamp}   #{note['frame_id']}   " + " ".join(note["text"].split())[:28])
    content = tk.Text(body, width=68, height=7, wrap="word", state="disabled")
    content.pack(fill="both", expand=True, pady=8)

    def select(_=None):
        selected = rows.curselection()
        content.configure(state="normal")
        content.delete("1.0", "end")
        if selected:
            content.insert("1.0", notes[selected[0]]["text"])
        content.configure(state="disabled")

    def delete():
        selected = rows.curselection()
        if not selected or not messagebox.askyesno("删除事件笔记", "删除这条笔记？此操作不可撤销。", parent=window):
            return
        index = selected[0]
        try:
            events.remove(config, notes[index]["id"])
        except Exception:
            messagebox.showerror("事件笔记", "删除失败，请稍后再试。", parent=window)
            return
        notes.pop(index)
        rows.delete(index)
        if notes:
            rows.selection_set(min(index, len(notes)-1))
        else:
            heading.configure(text="暂时没有笔记")
        select()

    rows.bind("<<ListboxSelect>>", select)
    if notes:
        rows.selection_set(0)
        select()
    ttk.Button(body, text="删除所选笔记", command=delete).pack(side="left")
    ttk.Button(body, text="关闭", command=window.destroy).pack(side="right")


def main(*, archive_path=None):
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image, ImageTk

    config = load_config()
    path = archive_path or archive(config)
    root = tk.Tk()
    root.title("FocusLedger · 屏幕截图回看")
    root.configure(background="#111c2a")
    root.minsize(690, 230)
    header = tk.Label(root, text="", bg="#111c2a", fg="#f3fafb", font=("Microsoft YaHei UI", 11))
    header.pack(padx=12, pady=12)
    image = tk.Label(root, text="", bg="#111c2a", fg="#cbd8ed")
    image.pack(expand=True)
    tools = ttk.Frame(root, padding=8)
    tools.pack(fill=tk.X)
    current = None
    display = tk.StringVar(value="所有屏幕")
    choices = ttk.Combobox(tools, textvariable=display, state="readonly", width=17)
    choices.pack(side="left", padx=6)

    def show(step):
        nonlocal current
        try:
            if not path.is_file():
                header.configure(text="还没有截图。请在看板的感知器管理中开启。")
                return
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                names = [x[0] for x in db.execute("SELECT DISTINCT display FROM frames ORDER BY display")]
                choices["values"] = ["所有屏幕", *names]
                if display.get() not in names:
                    display.set("所有屏幕")
                target = display.get() if display.get() in names else None
                direction = "id > ? ORDER BY id ASC" if step > 0 else "id < ? ORDER BY id DESC"
                anchor = current if step and current else 2**63-1
                row = db.execute("SELECT * FROM frames WHERE (? IS NULL OR display=?) AND " +
                                 direction + " LIMIT 1", (target, target, anchor)).fetchone()
            if row is None:
                if not step or not names:
                    current = None
                    image.configure(image="", text="还没有保存的画面")
                    image.preview = None
                    header.configure(text="本机截图库")
                else:
                    root.bell()
                return
            current = row["id"]
            with Image.open(io.BytesIO(unprotect(row["image"]))) as frame:
                frame.thumbnail((int(root.winfo_screenwidth()*.84), int(root.winfo_screenheight()*.74)))
                image.preview = ImageTk.PhotoImage(frame)
            image.configure(image=image.preview, text="")
            stamp = datetime.fromtimestamp(row["at"]).strftime("%Y-%m-%d  %H:%M:%S")
            header.configure(text=f"{stamp}    ·    {row['display']}    ·    {row['w']} × {row['h']}")
        except Exception:
            current = None
            image.configure(image="", text="请使用保存图片的 Windows 账户打开，或稍后重试。")
            image.preview = None
            header.configure(text="暂时无法读取本地画面")

    note_state = "disabled" if archive_path else "normal"
    if archive_path:
        ttk.Label(tools, text="外置归档").pack(side="left", padx=3)
    choices.bind("<<ComboboxSelected>>", lambda _: show(0))
    ttk.Button(tools, text="← 上一张", command=lambda: show(-1)).pack(side="left", padx=3)
    ttk.Button(tools, text="下一张 →", command=lambda: show(1)).pack(side="left", padx=3)
    ttk.Button(tools, text="最新", command=lambda: show(0)).pack(side="left", padx=3)
    ttk.Button(tools, text="整理事件", state=note_state, command=lambda: _draft(root, config, current)).pack(side="left", padx=3)
    ttk.Button(tools, text="事件笔记", state=note_state, command=lambda: _notes(root, config)).pack(side="left", padx=3)
    ttk.Button(tools, text="关闭", command=root.destroy).pack(side="right", padx=3)
    root.bind("<Left>", lambda _: show(-1))
    root.bind("<Right>", lambda _: show(1))
    root.bind("<Escape>", lambda _: root.destroy())
    show(0)
    root.mainloop()


if __name__ == "__main__":
    main()

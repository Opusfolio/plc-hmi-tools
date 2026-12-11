"""Paged, read-only search of the archive's Unicode text records."""
from array import array
import re
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText


PAGE = 80


def preview(text, match=None):
    if not text:
        return "（空字符串）"
    start = max(0, match.start() - 20) if match else 0
    end = min(len(text), start + 115)
    sample = text[start:end].replace("\r\n", " ↵ ").replace("\n", " ↵ ").replace("\r", " ↵ ").replace("\t", " ")
    return ("…" if start else "") + sample + ("…" if end < len(text) else "")


class ArchiveBrowser:
    def __init__(self, parent, project):
        self.window = win = tk.Toplevel(parent)
        win.geometry("960x690")
        win.minsize(640, 400)
        self.scan_timer = None
        self.body_timer = None
        self.query = tk.StringVar(win)
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text="查找文本").pack(side="left")
        self.entry = ttk.Entry(bar, textvariable=self.query)
        self.entry.pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(bar, text="清空", command=lambda: self.query.set("")).pack(side="left")
        self.status = ttk.Label(win, padding=(10, 1))
        self.status.pack(fill="x")
        split = ttk.Panedwindow(win, orient="vertical")
        split.pack(fill="both", expand=True, padx=8, pady=5)
        upper, lower = ttk.Frame(split), ttk.Frame(split)
        split.add(upper, weight=2)
        split.add(lower, weight=3)
        self.listing = ttk.Treeview(upper, show="headings", selectmode="browse",
                                    columns=("offset", "length", "preview"))
        for field, label, width in (("offset", "字节偏移（十六进制）", 150), ("length", "字符数", 80), ("preview", "文本预览", 580)):
            self.listing.heading(field, text=label, anchor="w")
            self.listing.column(field, width=width, minwidth=60, stretch=field == "preview", anchor="w")
        scroll = ttk.Scrollbar(upper, orient="vertical", command=self.listing.yview)
        self.listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.listing.pack(fill="both", expand=True)
        pages = ttk.Frame(lower)
        pages.pack(fill="x", pady=(4, 6))
        self.prev = ttk.Button(pages, text="上一页", command=lambda: self.page_by(-1))
        self.prev.pack(side="left")
        self.next = ttk.Button(pages, text="下一页", command=lambda: self.page_by(1))
        self.next.pack(side="left", padx=4)
        self.detail = ttk.Label(pages)
        self.detail.pack(side="left", padx=9)
        self.body = ScrolledText(lower, wrap="none", state="disabled", font=("Consolas", 11))
        xscroll = ttk.Scrollbar(lower, orient="horizontal", command=self.body.xview)
        self.body.configure(xscrollcommand=xscroll.set)
        self.body.tag_configure("found", background="#ffe29d", foreground="#1b1b1b")
        xscroll.pack(side="bottom", fill="x")
        self.body.pack(fill="both", expand=True)
        self.listing.bind("<<TreeviewSelect>>", self.select)
        self.query.trace_add("write", self.restart)
        win.bind("<Control-f>", lambda _: self.focus_search())
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.set_project(project)
        self.focus_search()

    def set_project(self, project):
        self.project = project
        self.window.title(f"搜索工程文本 · {project.path.name}")
        self.query.set("")

    def focus_search(self):
        self.window.lift()
        self.entry.focus_set()
        self.entry.select_range(0, "end")
        return "break"

    def cancel(self, attr):
        handle = getattr(self, attr)
        if handle is not None:
            self.window.after_cancel(handle)
            setattr(self, attr, None)

    def close(self):
        self.cancel("scan_timer")
        self.cancel("body_timer")
        self.window.destroy()

    def restart(self, *_):
        self.cancel("scan_timer")
        self.cancel("body_timer")
        query = self.query.get()
        self.pattern = re.compile(re.escape(query), re.IGNORECASE) if query else None
        self.page = 0
        self.cursor = 0
        self.finished = not query
        self.indices = array("I") if query else range(len(self.project.records))
        self.render()
        if query:
            self.scan_timer = self.window.after(100, self.scan)

    def scan(self):
        self.scan_timer = None
        rows = self.project.records
        old = len(self.indices)
        stop = min(len(rows), self.cursor + 400)
        for i in range(self.cursor, stop):
            if self.pattern.search(rows[i].text):
                self.indices.append(i)
        self.cursor = stop
        self.finished = stop == len(rows)
        if old < (self.page + 1) * PAGE and old < len(self.indices):
            self.fill_rows(old)
        self.update_status()
        if not self.finished:
            self.scan_timer = self.window.after(1, self.scan)

    def page_by(self, delta):
        target = self.page + delta
        if 0 <= target and target * PAGE < len(self.indices):
            self.page = target
            self.render()

    def fill_rows(self, start):
        begin = self.page * PAGE
        for pos in range(max(begin, start), min(len(self.indices), begin + PAGE)):
            i = self.indices[pos]
            row = self.project.records[i]
            snippet = preview(row.text, self.pattern.search(row.text) if self.pattern else None)
            self.listing.insert("", "end", iid=str(i),
                                values=(f"0x{row.offset:08X}", f"{len(row.text):,}", snippet))
        items = self.listing.get_children()
        if items and not self.listing.selection():
            self.listing.selection_set(items[0])

    def update_status(self):
        count = len(self.indices)
        pages = (count + PAGE - 1) // PAGE
        info = f"第 {self.page + 1}/{pages} 页" if pages else "无匹配记录"
        status = f"{count:,} 条匹配" if self.pattern else f"全部 {count:,} 条文本记录"
        if not self.finished:
            status += f" · 已检索 {self.cursor:,}/{len(self.project.records):,}"
        self.status.configure(text=f"{status}    {info}")
        self.prev.state(["!disabled" if self.page else "disabled"])
        self.next.state(["!disabled" if self.page + 1 < pages else "disabled"])

    def render(self):
        self.listing.delete(*self.listing.get_children())
        self.show_body("")
        self.detail.configure(text="")
        self.fill_rows(self.page * PAGE)
        self.update_status()

    def select(self, _=None):
        selected = self.listing.selection()
        if selected:
            row = self.project.records[int(selected[0])]
            self.detail.configure(text=f"字节区间 [0x{row.offset:X}, 0x{row.end:X})   ·   {len(row.text):,} 字符")
            self.show_body(row.text)

    def show_body(self, text):
        self.cancel("body_timer")
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        self.body.configure(state="disabled")
        match = self.pattern.search(text) if self.pattern else None
        def insert(start):
            # Large fields (including multiline ST) should not freeze paging or typing.
            self.body_timer = None
            end = min(start + 32768, len(text))
            self.body.configure(state="normal")
            self.body.insert("end-1c", text[start:end])
            self.body.configure(state="disabled")
            if end < len(text):
                self.body_timer = self.window.after(1, insert, end)
            elif match:
                where = self.body.search(self.query.get(), "1.0", nocase=True, stopindex="end")
                if where:
                    self.body.tag_add("found", where, f"{where}+{len(match.group(0))}c")
                    self.body.see(where)
        if text:
            insert(0)

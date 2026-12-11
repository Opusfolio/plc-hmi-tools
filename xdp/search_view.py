"""工程内的对象与内容搜索。"""
import tkinter as tk
from tkinter import ttk, messagebox


class SearchWindow(tk.Toplevel):
    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.title("搜索工程")
        self.geometry("720x440")
        self.transient(parent)
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        self.query = ttk.Entry(bar)
        self.query.pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="搜索", command=self.search).pack(side="left", padx=(6, 0))
        self.query.bind("<Return>", self.search)
        frame = ttk.Frame(self, padding=(8, 0))
        frame.pack(fill="both", expand=True)
        self.results = ttk.Treeview(frame, columns=("title", "location"), show="headings", selectmode="browse")
        self.results.heading("title", text="工程对象", anchor="w")
        self.results.heading("location", text="归档位置", anchor="w")
        self.results.column("title", width=240)
        self.results.column("location", width=340)
        scroll = ttk.Scrollbar(frame, command=self.results.yview)
        self.results.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.results.pack(fill="both", expand=True)
        self.results.bind("<Double-1>", self.open_result)
        self.results.bind("<Return>", self.open_result)
        bottom = ttk.Frame(self, padding=8)
        bottom.pack(fill="x")
        self.status = ttk.Label(bottom, text="输入对象名称或要查找的文字")
        self.status.pack(side="left")
        ttk.Button(bottom, text="定位选中对象", command=self.open_result).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.query.focus_set()

    def search(self, _event=None):
        keyword = self.query.get().strip()
        self.results.delete(*self.results.get_children())
        if not keyword:
            self.status.configure(text="请输入要搜索的文字")
            return
        try:
            matches = self.editor.catalog.search(keyword, limit=201)
        except Exception as exc:
            messagebox.showerror("搜索失败", str(exc), parent=self)
            return
        for node in matches[:200]:
            self.results.insert("", "end", iid=node.id, values=(node.title, node.member))
        self.status.configure(text="显示前 200 条，请细化搜索词" if len(matches) > 200 else f"找到 {len(matches)} 个对象")
        if matches:
            self.results.selection_set(matches[0].id)
            self.results.focus(matches[0].id)

    def open_result(self, _event=None):
        selected = self.results.selection()
        if selected:
            self.editor.reveal(selected[0])
            self.destroy()

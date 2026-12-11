"""信捷梯形图的分页画布。"""
import tkinter as tk
from tkinter import ttk

from ladder_view import page_count, page_layout


class LadderTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.ladder = None
        self.page = 0
        self.count = 0
        bar = ttk.Frame(self, padding=4)
        bar.grid(row=0, column=0, sticky="ew")
        self.previous = ttk.Button(bar, text="上一页", command=lambda: self.draw(self.page - 1))
        self.previous.pack(side="left")
        self.page_label = ttk.Label(bar, padding=(8, 0))
        self.page_label.pack(side="left")
        self.next_button = ttk.Button(bar, text="下一页", command=lambda: self.draw(self.page + 1))
        self.next_button.pack(side="left")
        self.canvas = tk.Canvas(self, background="white", highlightthickness=0)
        sy = ttk.Scrollbar(self, command=self.canvas.yview)
        sx = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=sx.set, yscrollcommand=sy.set)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        sy.grid(row=1, column=1, sticky="ns")
        sx.grid(row=2, column=0, sticky="ew")
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-int(e.delta / 120), "units"))

    def load(self, ladder):
        self.ladder = ladder
        self.count = page_count(ladder)
        self.draw(0)

    def draw(self, index):
        if not 0 <= index < self.count:
            return
        self.page = index
        self.page_label.configure(text=f"{index + 1} / {self.count}")
        self.previous.state(["disabled" if index == 0 else "!disabled"])
        self.next_button.state(["disabled" if index + 1 == self.count else "!disabled"])
        w, h, items = page_layout(self.ladder, index)
        c = self.canvas
        c.delete("all")
        for item in items:
            kind, *args = item
            if kind == "line":
                x, y, end_x, end_y, color = args
                c.create_line(x, y, end_x, end_y, fill=color)
            elif kind == "text":
                x, y, text, color = args
                c.create_text(x, y, text=text, fill=color, font=("Microsoft YaHei UI", 9))
            else:
                x, y, width, height, color = args
                shape = c.create_oval if kind == "oval" else c.create_rectangle
                shape(x, y, x + width, y + height, outline=color, fill="white")
        c.configure(scrollregion=(0, 0, w, h))
        c.xview_moveto(0)
        c.yview_moveto(0)

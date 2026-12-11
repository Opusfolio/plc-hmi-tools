"""按原始字节偏移查看归档。"""
import tkinter as tk
from tkinter import ttk, messagebox
from project_ui.table_view import DataTable


class HexTab(ttk.Frame):
    page_size = 1024

    def __init__(self, parent):
        super().__init__(parent)
        self.data = b""
        bar = ttk.Frame(self, padding=5)
        bar.pack(fill="x")
        ttk.Label(bar, text="偏移（十六进制）").pack(side="left")
        self.address = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.address, width=12)
        entry.pack(side="left", padx=4)
        entry.bind("<Return>", self.jump)
        ttk.Button(bar, text="跳转", command=self.jump).pack(side="left")
        self.previous = ttk.Button(bar, text="上一页", command=lambda: self.show(self.offset - self.page_size))
        self.previous.pack(side="left", padx=(6, 2))
        self.next_button = ttk.Button(bar, text="下一页", command=lambda: self.show(self.offset + self.page_size))
        self.next_button.pack(side="left")
        self.size = ttk.Label(bar, padding=(6, 0))
        self.size.pack(side="left")
        self.table = DataTable(self, fixed_font=True)
        self.table.pack(fill="both", expand=True)

    def load(self, data):
        self.data = data
        self.size.configure(text=f"{len(data):,} 字节")
        self.show(0)

    def jump(self, _event=None):
        try:
            pos = int(self.address.get().strip(), 16)
            if not 0 <= pos < max(1, len(self.data)):
                raise ValueError
        except ValueError:
            messagebox.showerror("偏移无效", "请输入归档范围内的十六进制字节偏移。", parent=self)
            return
        self.show(pos)

    def show(self, pos):
        pos = max(0, min(pos, len(self.data) - 1))
        self.offset = pos = pos // 16 * 16
        self.address.set(f"{pos:08X}")
        self.previous.state(["disabled" if pos == 0 else "!disabled"])
        self.next_button.state(["disabled" if pos + self.page_size >= len(self.data) else "!disabled"])
        rows = []
        for index in range(pos, min(pos + self.page_size, len(self.data)), 16):
            segment = self.data[index:index+16]
            ascii_text = "".join(chr(x) if 32 <= x < 127 else "." for x in segment)
            rows.append((f"{index:08X}", segment.hex(" ").upper(), ascii_text))
        self.table.set_data(("字节偏移", "十六进制数据", "ASCII"), rows)

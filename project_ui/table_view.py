"""Read-only tables shared by the two offline project browsers."""
import csv
import io
from tkinter import font as tkfont
from tkinter import ttk


class DataTable(ttk.Frame):
    def __init__(self, parent, *, fixed_font=False):
        super().__init__(parent)
        self.style_name = "Hex.Treeview" if fixed_font else "Treeview"
        if fixed_font:
            ttk.Style(self).configure(self.style_name, font="TkFixedFont")
        self.tree = ttk.Treeview(self, show="headings", selectmode="extended", style=self.style_name)
        vertical = ttk.Scrollbar(self, command=self.tree.yview)
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree.bind("<Control-c>", self.copy_rows)
        self.tree.bind("<Control-a>", self.select_all)
        self.rows = ()

    def set_data(self, headers, rows):
        self.tree.delete(*self.tree.get_children())
        self.rows = tuple(tuple("" if v is None else str(v) for v in row) for row in rows)
        keys = tuple(f"c{i}" for i in range(len(headers)))
        self.tree.configure(columns=keys)
        style = ttk.Style(self.tree)
        body_font = tkfont.Font(root=self.tree, font=style.lookup(self.style_name, "font") or "TkDefaultFont")
        header_font = tkfont.Font(root=self.tree, font=style.lookup("Treeview.Heading", "font") or "TkHeadingFont")
        # Measure the actual font. A Chinese glyph and an ASCII letter occupy
        # different pixel widths even when they count as one character each.
        widths = [header_font.measure(s) for s in headers]
        measured = {}
        limit = max(360, body_font.measure("0") * 64)
        for i, row in enumerate(self.rows):
            values = []
            for j, value in enumerate(row):
                value = value.replace("\t", "    ")
                value = " ↵ ".join(value.splitlines()) if "\n" in value or "\r" in value else value
                values.append(value)
                if widths[j] < limit:
                    if value not in measured:
                        measured[value] = min(limit, body_font.measure(value[:160]))
                    widths[j] = max(widths[j], measured[value])
            self.tree.insert("", "end", iid=str(i), values=values)
        for key, label, width in zip(keys, headers, widths):
            natural = max(72, width + 24)
            self.tree.heading(key, text=label, anchor="w")
            self.tree.column(key, anchor="w", width=natural, minwidth=40, stretch=False)
        self.tree.xview_moveto(0)
        self.tree.yview_moveto(0)

    def select_all(self, _event):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def copy_rows(self, _event):
        selected = self.tree.selection()
        if selected:
            buffer = io.StringIO(newline="")
            writer = csv.writer(buffer, delimiter="\t", lineterminator="\r\n")
            writer.writerows(self.rows[int(item)] for item in selected)
            self.clipboard_clear()
            self.clipboard_append(buffer.getvalue().removesuffix("\r\n"))
        return "break"

"""信捷 XDP 工程浏览与副本编辑界面。"""
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from catalog import Catalog
from instruction_reference import VENDOR_VERSION
from workflow import apply_manifest, export_bundle
from xdp_core import load_project

sys.path.append(str(Path(__file__).resolve().parents[1]))
from project_ui.table_view import DataTable


def text_box(parent, **options):
    frame = ttk.Frame(parent)
    area = tk.Text(frame, wrap="none", font=("Consolas", 11), padx=9, pady=7, **options)
    vertical = ttk.Scrollbar(frame, command=area.yview)
    horizontal = ttk.Scrollbar(frame, orient="horizontal", command=area.xview)
    area.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    area.grid(row=0, column=0, sticky="nsew")
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    return frame, area


class Editor:
    def __init__(self, root):
        self.root = root
        self.project = self.catalog = self.active = None
        self.nodes = {}
        self.st_changes = {}
        self.field_changes = {}
        self.fields_cache = {}
        self.current_fields = {}
        self.search_window = None
        root.title("信捷 XDP 工程工具")
        root.geometry("1160x745")
        root.minsize(780, 460)
        root.protocol("WM_DELETE_WINDOW", self.close)

        toolbar = ttk.Frame(root, padding=(8, 7))
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="打开工程…", command=self.choose).pack(side="left")
        self.project_buttons = []
        for label, action in [("导出解析包…", self.export), ("按清单生成副本…", self.apply),
                              ("搜索工程…", self.search)]:
            button = ttk.Button(toolbar, text=label, command=action, state="disabled")
            button.pack(side="left", padx=(6, 0))
            self.project_buttons.append(button)
        self.save_button = ttk.Button(toolbar, text="保存编辑副本…", command=self.save, state="disabled")
        self.save_button.pack(side="left", padx=6)
        self.project_label = ttk.Label(toolbar, text="请选择信捷 .xdp 工程")
        self.project_label.pack(side="left", padx=4)
        ttk.Button(toolbar, text="关于", command=lambda: messagebox.showinfo(
            "信捷 XDP 工程工具", f"制作依据 {VENDOR_VERSION}\n指令索引见 reference/README.md",
            parent=root)).pack(side="right")

        split = ttk.Panedwindow(root, orient="horizontal")
        split.pack(fill="both", expand=True, padx=8)
        nav, body = ttk.Frame(split), ttk.Frame(split)
        split.add(nav, weight=1)
        split.add(body, weight=3)
        self.tree = ttk.Treeview(nav, show="tree", selectmode="browse")
        self.tree.column("#0", width=270, minwidth=170)
        scroll = ttk.Scrollbar(nav, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.select)

        head = ttk.Frame(body, padding=(4, 2))
        head.pack(fill="x")
        self.heading = ttk.Label(head, text="工程概览", font=("Microsoft YaHei UI", 11, "bold"))
        self.heading.pack(side="left")
        self.export_st_button = ttk.Button(head, text="导出当前 ST…", command=self.export_st)
        self.pages = ttk.Notebook(body)
        self.pages.pack(fill="both", expand=True)
        self.ladder_tab = None
        self.hex_tab = None
        self.source_tab, self.text = text_box(self.pages, undo=True, maxundo=200)
        self.table_tab = DataTable(self.pages)
        self.pages.add(self.source_tab, text="内容")
        self.text.bind("<<Modified>>", self.edited)
        self.text.insert("1.0", "打开 .xdp 工程以查看程序与配置。")
        self.text.configure(state="disabled")
        self.fields_tab = ttk.Frame(self.pages, padding=5)
        self.fields = ttk.Treeview(self.fields_tab, columns=("path", "value"), show="headings",
                                   selectmode="browse")
        self.fields.heading("path", text="字段", anchor="w")
        self.fields.heading("value", text="当前值", anchor="w")
        self.fields.column("path", width=340, stretch=True)
        self.fields.column("value", width=330, stretch=True)
        fscroll = ttk.Scrollbar(self.fields_tab, command=self.fields.yview)
        fscrollx = ttk.Scrollbar(self.fields_tab, orient="horizontal", command=self.fields.xview)
        self.fields.configure(yscrollcommand=fscroll.set, xscrollcommand=fscrollx.set)
        self.fields.grid(row=0, column=0, sticky="nsew")
        fscroll.grid(row=0, column=1, sticky="ns")
        fscrollx.grid(row=1, column=0, sticky="ew")
        self.fields_tab.rowconfigure(0, weight=1)
        self.fields_tab.columnconfigure(0, weight=1)
        fbar = ttk.Frame(self.fields_tab)
        fbar.grid(row=2, column=0, sticky="ew", pady=(5, 0))
        self.edit_button = ttk.Button(fbar, text="修改选中字段…", command=self.edit_field)
        self.edit_button.pack(side="left")
        self.reset_button = ttk.Button(fbar, text="还原选中字段", command=self.reset_field)
        self.reset_button.pack(side="left", padx=6)
        self.fields.bind("<Double-1>", self.double_click_field)
        self.fields.bind("<Return>", self.edit_field)
        self.fields.bind("<<TreeviewSelect>>", self.field_selected)
        self.fields.tag_configure("changed", foreground="#005998")

        self.status = ttk.Label(root, padding=(10, 5))
        self.status.pack(fill="x")
        root.bind("<Control-o>", self.choose)
        root.bind("<Control-s>", self.save)
        root.bind("<Control-f>", self.search)

    def choose(self, _event=None):
        path = filedialog.askopenfilename(parent=self.root, title="打开信捷工程",
                                          filetypes=[("信捷 XDP 工程", "*.xdp")])
        if path:
            self.open(path)
        return "break"

    def open(self, path):
        try:
            project = load_project(path)
            catalog = Catalog(project)
        except Exception as exc:
            messagebox.showerror("无法打开工程", str(exc), parent=self.root)
            return False
        if not self.can_discard():
            return False
        self.display(project, catalog)
        return True

    def display(self, project, catalog, selected=None):
        if self.search_window and self.search_window.winfo_exists():
            self.search_window.destroy()
        self.project, self.catalog, self.active = project, catalog, None
        self.nodes = {node.id: node for node in catalog.nodes}
        self.st_changes.clear()
        self.field_changes.clear()
        self.fields_cache.clear()
        self.tree.delete(*self.tree.get_children())
        for node in catalog.nodes:
            self.tree.insert(node.parent, "end", iid=node.id, text=node.title)
        self.project_label.configure(text=project.path.name)
        self.root.title(f"{project.path.name} · 信捷 XDP 工程工具")
        for button in self.project_buttons:
            button.state(["!disabled"])
        if self.nodes:
            item = selected if selected in self.nodes else catalog.nodes[0].id
            self.reveal(item)
        self.refresh_status()

    def reveal(self, item):
        self.tree.selection_set(item)
        self.tree.focus(item)
        self.tree.see(item)
        self.select()

    def select(self, _event=None):
        selection = self.tree.selection()
        if not selection or selection[0] == self.active:
            return
        self.capture_st()
        self.active = selection[0]
        node = self.nodes[self.active]
        self.heading.configure(text=node.title)
        self.export_st_button.pack_forget()
        for tab in self.pages.tabs():
            self.pages.forget(tab)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        content_tab = self.source_tab
        source = ""
        extra_source = None
        if node.block:
            source = self.st_changes.get(node.block, self.project.get_block(node.block).source)
            self.pages.add(self.source_tab, text="ST 正文")
            self.export_st_button.pack(side="right")
        else:
            try:
                table = self.catalog.table(node.id)
                if table is None:
                    source = self.catalog.detail(node.id)
                else:
                    self.table_tab.set_data(*table)
                    extra_source = self.catalog.table_source(node.id)
                    source = extra_source or ""
                    content_tab = self.table_tab
            except Exception as exc:
                source = f"无法读取对象：{exc}"
            self.pages.add(content_tab, text="工程内容")
        self.text.insert("1.0", source)
        try:
            self.show_fields(node)
        except Exception as exc:
            self.clear_fields()
            self.status.configure(text=f"无法读取可编辑字段：{exc}")
        if not node.block:
            self.text.configure(state="disabled")
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.text.yview_moveto(0)
        self.text.xview_moveto(0)
        if extra_source:
            self.pages.add(self.source_tab, text="原始详情")
        self.show_ladder(node)
        self.show_hex(node)
        self.pages.select(content_tab)

    def show_hex(self, node):
        if self.hex_tab and str(self.hex_tab) in self.pages.tabs():
            self.pages.forget(self.hex_tab)
        data = self.catalog.hex_bytes(node.id)
        if data is None:
            return
        if self.hex_tab is None:
            from hex_tab import HexTab
            self.hex_tab = HexTab(self.pages)
        self.hex_tab.load(data)
        self.pages.add(self.hex_tab, text="十六进制")

    def show_ladder(self, node):
        if self.ladder_tab and str(self.ladder_tab) in self.pages.tabs():
            self.pages.forget(self.ladder_tab)
        ladder = self.catalog.ladder(node.id)
        if ladder is None:
            return
        if self.ladder_tab is None:
            from ladder_tab import LadderTab
            self.ladder_tab = LadderTab(self.pages)
        self.ladder_tab.load(ladder)
        self.pages.add(self.ladder_tab, text="梯形图")

    def clear_fields(self):
        self.current_fields.clear()
        self.fields.delete(*self.fields.get_children())
        if str(self.fields_tab) in self.pages.tabs():
            self.pages.forget(self.fields_tab)

    def show_fields(self, node):
        self.clear_fields()
        if not node.member or not node.path:
            return
        if node.member not in self.fields_cache:
            self.fields_cache[node.member] = self.project.config_fields(node.member)
        prefix = node.path.rstrip("/") + "/"
        for field in self.fields_cache[node.member]:
            if field.path != node.path and not field.path.startswith(prefix):
                continue
            self.current_fields[field.path] = field
            name = field.path[len(prefix):] if field.path.startswith(prefix) else field.path.rsplit("/", 1)[-1]
            name = getattr(field, "label", "") or name
            key = (node.member, field.path)
            new = self.field_changes.get(key, {}).get("value", field.value)
            self.fields.insert("", "end", iid=field.path, values=(name, self.preview(new)),
                               tags=("changed",) if key in self.field_changes else ())
        if self.current_fields:
            self.pages.add(self.fields_tab, text=f"可编辑字段 ({len(self.current_fields)})")
        self.field_selected()

    @staticmethod
    def preview(value):
        return " ↵ ".join(value.splitlines())[:260]

    def field_selected(self, _event=None):
        selected = self.fields.selection()
        self.edit_button.state(["!disabled" if selected else "disabled"])
        key = (self.nodes[self.active].member, selected[0]) if selected and self.active else None
        self.reset_button.state(["!disabled" if key in self.field_changes else "disabled"])

    def double_click_field(self, event):
        row = self.fields.identify_row(event.y)
        if row:
            self.fields.selection_set(row)
            self.edit_field()

    def change_value(self, path, value):
        node = self.nodes[self.active]
        old = self.current_fields[path].value
        key = (node.member, path)
        if old == value:
            self.field_changes.pop(key, None)
        else:
            self.field_changes[key] = {"member": node.member, "path": path, "old": old, "value": value}
        self.fields.set(path, "value", self.preview(value))
        self.fields.item(path, tags=("changed",) if key in self.field_changes else ())
        self.field_selected()
        self.refresh_status()

    def edit_field(self, _event=None):
        selected = self.fields.selection()
        if not selected:
            return "break"
        path = selected[0]
        node = self.nodes[self.active]
        old = self.current_fields[path].value
        value = self.field_changes.get((node.member, path), {}).get("value", old)
        dialog = tk.Toplevel(self.root)
        dialog.transient(self.root)
        dialog.title("修改配置字段")
        dialog.geometry("680x270")
        ttk.Label(dialog, text=f"{node.title}\n{node.member}\n{path}", wraplength=640,
                  padding=(8, 5)).pack(anchor="w")
        frame, area = text_box(dialog, undo=True)
        frame.pack(fill="both", expand=True, padx=8)
        area.insert("1.0", value)
        bar = ttk.Frame(dialog, padding=6)
        bar.pack(fill="x")
        def confirm(_event=None):
            self.change_value(path, area.get("1.0", "end-1c"))
            dialog.destroy()
        ttk.Button(bar, text="确定", command=confirm).pack(side="right")
        ttk.Button(bar, text="取消", command=dialog.destroy).pack(side="right", padx=6)
        dialog.bind("<Control-Return>", confirm)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.grab_set()
        area.focus_set()
        return "break"

    def reset_field(self):
        selected = self.fields.selection()
        if selected:
            self.change_value(selected[0], self.current_fields[selected[0]].value)

    def edited(self, _event=None):
        if self.text.edit_modified():
            self.capture_st()
            self.text.edit_modified(False)

    def capture_st(self):
        if not self.active or not self.nodes[self.active].block:
            return
        node = self.nodes[self.active]
        value = self.text.get("1.0", "end-1c")
        if value == self.project.get_block(node.block).source:
            self.st_changes.pop(node.block, None)
        else:
            self.st_changes[node.block] = value
        self.tree.item(node.id, text=node.title + (" *" if node.block in self.st_changes else ""))
        self.refresh_status()

    def refresh_status(self):
        self.save_button.state(["!disabled" if self.st_changes or self.field_changes else "disabled"])
        if self.project:
            self.status.configure(text=f"XDPPro {self.project.version}    ·    "
                                       f"待保存 {len(self.st_changes)} 个 ST 块，{len(self.field_changes)} 个配置字段")

    def can_discard(self):
        self.capture_st()
        return not (self.st_changes or self.field_changes) or messagebox.askyesno(
            "放弃编辑", "当前工程有尚未写入副本的编辑，是否放弃？", parent=self.root, default="no")

    def close(self):
        if self.can_discard():
            self.root.destroy()

    def copy_name(self):
        return filedialog.asksaveasfilename(parent=self.root, title="保存为新的信捷工程副本",
                    defaultextension=".xdp", filetypes=[("信捷 XDP 工程", "*.xdp")],
                    initialdir=str(self.project.path.parent), initialfile=self.project.path.stem + "_修改版.xdp",
                    confirmoverwrite=False)

    def load_saved(self, path):
        try:
            project = load_project(path)
            self.display(project, Catalog(project), self.active)
            self.status.configure(text=f"已保存并回读    {path}")
        except Exception as exc:
            messagebox.showerror("副本已写入，重新打开失败", f"{path}\n{exc}", parent=self.root)

    def save(self, _event=None):
        self.capture_st()
        if not (self.st_changes or self.field_changes):
            return "break"
        path = self.copy_name()
        if path:
            try:
                self.project.write_copy(path, self.st_changes, list(self.field_changes.values()))
            except Exception as exc:
                messagebox.showerror("副本写入失败", str(exc), parent=self.root)
                return "break"
            self.load_saved(path)
        return "break"

    def apply(self):
        manifest = filedialog.askopenfilename(parent=self.root, title="选择变更清单",
                                               filetypes=[("UTF-8 JSON 清单", "*.json")])
        if not manifest:
            return
        path = self.copy_name()
        if path and self.can_discard():
            try:
                apply_manifest(self.project, Path(manifest), Path(path))
            except Exception as exc:
                messagebox.showerror("清单写回失败", str(exc), parent=self.root)
                return
            self.load_saved(path)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="导出已保存工程的解析包",
                    initialfile=self.project.path.stem + "_解析.zip", defaultextension=".zip",
                    filetypes=[("解析包", "*.zip")], confirmoverwrite=False)
        if path:
            try:
                export_bundle(self.project, Path(path))
                self.status.configure(text=f"解析包已导出    {path}")
            except Exception as exc:
                messagebox.showerror("导出失败", str(exc), parent=self.root)

    def export_st(self):
        node = self.nodes[self.active]
        if not node.block:
            return
        block = self.project.get_block(node.block)
        name = filedialog.asksaveasfilename(parent=self.root, title="导出当前 ST 正文", defaultextension=".st",
                    initialfile=block.name + ".st", filetypes=[("ST 源文件", "*.st")], confirmoverwrite=False)
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".st":
                    raise ValueError("请选择 .st 文件名。")
                with path.open("xb") as out:
                    out.write(self.text.get("1.0", "end-1c").encode("utf-8"))
                self.status.configure(text=f"已导出当前 ST 正文    {path}")
            except (OSError, ValueError) as exc:
                messagebox.showerror("导出失败", str(exc), parent=self.root)

    def search(self, _event=None):
        if not self.project:
            return "break"
        if self.search_window and self.search_window.winfo_exists():
            self.search_window.lift()
            return "break"
        from search_view import SearchWindow
        self.search_window = SearchWindow(self.root, self)
        return "break"


def run(path=None):
    root = tk.Tk()
    editor = Editor(root)
    if path:
        editor.open(path)
    root.mainloop()

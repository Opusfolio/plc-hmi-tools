"""Windows desktop browser for offline Sysctrl Studio archives."""
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from archive_browser import ArchiveBrowser
from instructions import VERSION_NOTE
from project_view import LABELS, NOTES, Project, pretty
import table_rows

sys.path.append(str(Path(__file__).resolve().parents[1]))
from project_ui.table_view import DataTable


def program_header(p):
    return f"{p['name']}   ·   {p['language']}   ·   {p['kind']}\n"


class Viewer:
    def __init__(self, root):
        self.root = root
        self.project = None
        self.browser = None
        self.views = {}
        self.active_raw = False
        root.title("SCPrj 工程工具")
        root.geometry("1120x740")
        root.minsize(720, 440)
        top = ttk.Frame(root, padding=(9, 7))
        top.pack(fill="x")
        ttk.Button(top, text="打开工程…", command=self.choose).pack(side="left")
        self.save = ttk.Button(top, text="导出解析包…", command=self.export, state="disabled")
        self.save.pack(side="left", padx=7)
        self.apply_button = ttk.Button(top, text="按清单生成副本…", command=self.apply_changes, state="disabled")
        self.apply_button.pack(side="left", padx=(0, 7))
        self.search_button = ttk.Button(top, text="搜索工程文本…", command=self.find_text, state="disabled")
        self.search_button.pack(side="left")
        ttk.Button(top, text="关于", command=lambda: messagebox.showinfo(
            "关于 SCPrj 工程工具", VERSION_NOTE, parent=root)).pack(side="right")
        self.title = ttk.Label(top, text="选择一个 .scprj 文件", font=("Microsoft YaHei UI", 11))
        self.title.pack(side="left", padx=12)
        split = ttk.Panedwindow(root, orient="horizontal")
        split.pack(fill="both", expand=True, padx=8, pady=(0, 5))
        nav = ttk.Frame(split)
        body = ttk.Frame(split)
        split.add(nav, weight=1)
        split.add(body, weight=4)
        self.tree = ttk.Treeview(nav, show="tree", selectmode="browse")
        self.tree.column("#0", width=260, minwidth=180)
        scrollbar = ttk.Scrollbar(nav, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.pages = ttk.Notebook(body)
        self.pages.pack(fill="both", expand=True)
        self.text_frame = text_frame = ttk.Frame(self.pages)
        self.pages.add(text_frame, text="工程内容")
        self.content = ScrolledText(text_frame, wrap="none", state="disabled",
                                    font=("Consolas", 11), padx=12, pady=8)
        h = ttk.Scrollbar(text_frame, orient="horizontal", command=self.content.xview)
        self.content.configure(xscrollcommand=h.set)
        h.pack(side="bottom", fill="x")
        self.content.pack(fill="both", expand=True)
        self.table = DataTable(self.pages)
        self.hex_table = DataTable(self.pages, fixed_font=True)
        self.drawing = ttk.Frame(self.pages)
        self.canvas = tk.Canvas(self.drawing, background="white", highlightthickness=0)
        sy = ttk.Scrollbar(self.drawing, orient="vertical", command=self.canvas.yview)
        sx = ttk.Scrollbar(self.drawing, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=sx.set, yscrollcommand=sy.set)
        sx.pack(side="bottom", fill="x")
        sy.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.rawbar = ttk.Frame(body)
        ttk.Label(self.rawbar, text="字节偏移（十六进制）").pack(side="left")
        self.address = ttk.Entry(self.rawbar, width=11)
        self.address.pack(side="left", padx=4)
        self.address.bind("<Return>", lambda _: self.show_hex())
        ttk.Button(self.rawbar, text="跳转", command=self.show_hex).pack(side="left")
        ttk.Button(self.rawbar, text="上一页", command=lambda:self.show_hex(-1024)).pack(side="left")
        ttk.Button(self.rawbar, text="下一页", command=lambda:self.show_hex(1024)).pack(side="left")
        self.status = ttk.Label(root, padding=(10, 3), text="")
        self.status.pack(side="bottom", anchor="w")
        root.bind("<Control-o>", lambda _:self.choose())
        root.bind("<Control-f>", self.find_text)
        self.write("点击“打开工程”选择 .scprj 文件。")

    def write(self, value):
        self.content.configure(state="normal")
        self.content.delete("1.0", "end")
        self.content.insert("1.0", value)
        self.content.configure(state="disabled")
        self.content.yview_moveto(0)
        self.content.xview_moveto(0)

    def choose(self):
        name = filedialog.askopenfilename(filetypes=[("Sysctrl Studio 工程", "*.scprj"), ("所有文件", "*")])
        if name:
            self.open(name)

    def find_text(self, _=None):
        if self.project:
            if self.browser is None or not self.browser.window.winfo_exists():
                self.browser = ArchiveBrowser(self.root, self.project)
            else:
                self.browser.focus_search()
        return "break"

    def apply_changes(self):
        from change_file import load_changes
        from writer import write_copy
        manifest = filedialog.askopenfilename(title="选择变更清单",
                                               filetypes=[("UTF-8 JSON 变更清单", "*.json")])
        if not manifest:
            return
        parent = filedialog.askdirectory(title="选择放置副本的父目录（将创建独立工程文件夹）")
        if not parent:
            return
        from tkinter import simpledialog
        name = simpledialog.askstring("新工程名称", "副本名称（同时用作文件夹名和工程名）",
                                      initialvalue=self.project.path.stem + "_修改版", parent=self.root)
        if name is None:
            return
        name = name.strip()
        if not name or name in {".", ".."} or any(ch in name for ch in '<>:"/\\|?*') or name.endswith("."):
            messagebox.showerror("名称无效", "请输入有效的 Windows 文件名。", parent=self.root)
            return
        try:
            changes = load_changes(manifest)
            changes.setdefault("source_sha256", self.project.container["file_sha256"])
            path = write_copy(self.project.path, Path(parent) / name / (name + ".scprj"), changes)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            messagebox.showerror("写回失败", str(exc), parent=self.root)
            return
        self.open(path)

    def open(self, path):
        try:
            project = Project.open(path)
        except Exception as exc:
            messagebox.showerror("无法打开工程", str(exc), parent=self.root)
            return False
        self.project = project
        self.search_button.state(["!disabled"])
        if self.browser is not None and self.browser.window.winfo_exists():
            self.browser.set_project(project)
        self.title.configure(text=project.path.name)
        self.save.state(["!disabled"])
        self.apply_button.state(["!disabled"])
        self.tree.delete(*self.tree.get_children())
        self.views.clear()
        def add(parent, title, fn, kind="text", opened=False):
            item = self.tree.insert(parent, "end", text=title, open=opened)
            self.views[item] = (kind, fn)
            return item
        def add_details(parent, record):
            for field, value in table_rows.subcollections(record):
                section = add(parent, f"{table_rows.label(field)}  ({len(value)})",
                              lambda v=value: v, "variables" if field == "members" else "data")
                if isinstance(value, dict):
                    add_details(section, value)
                else:
                    for pos, obj in enumerate(value, 1):
                        if isinstance(obj, dict) and any(table_rows.subcollections(obj)):
                            title = obj.get("name") or obj.get("variable") or str(pos)
                            child = add(section, title, lambda v=obj: v, "data")
                            add_details(child, obj)

        main = add("", "工程概览", lambda: ([("工程", project.path.name), *project.summary_rows(),
                                             ("说明", NOTES), *(("解析提示", msg) for msg in
                                                 project.configuration["warnings"])]), kind="overview")
        group = add("", f"程序块  ({len(project.programs)})",
                    lambda: project.programs, kind="programs", opened=True)
        for p in project.programs:
            item = add(group, f"{p['name']}   [{p['language']}]",
                       lambda p=p:p.get("source", p.get("reason") or
                           f"{program_header(p)}\n{len(p.get('networks', []))} 个梯形图网络"))
            add(item, f"局部变量  ({len(p['variables'])})", lambda p=p:p["variables"], kind="variables")
            for net in p.get("networks", []):
                add(item, f"网络 {net['number']}   {net['title']}", lambda net=net:net, kind="network")
        for key, label in LABELS.items():
            values = project.configuration.get(key, [])
            if not values:
                continue
            category = add("", f"{label}  ({len(values)})", lambda vals=values:vals, kind="data")
            if key == "object_index":
                continue
            for item in values:
                title = item.get("name") or item.get("variable") or str(item.get("offset",""))
                if key == "global_tables":
                    add(category, title, lambda v=item:v["variables"], kind="variables")
                else:
                    entry = add(category, title, lambda v=item:v, kind="data")
                    add_details(entry, item)
        metadata = {"工程":project.configuration["metadata"], "文件容器":project.container}
        entry = add("", "工程元数据与文件头", lambda: metadata, "data")
        add_details(entry, metadata)
        add("", "完整归档（十六进制）", lambda:None, "hex")
        self.status.configure(text=f"{project.path}    ·    {len(project.raw):,} 字节归档")
        self.tree.selection_set(main)
        self.tree.focus(main)
        self.select()
        return True

    def select(self, _=None):
        selection = self.tree.selection()
        if not selection or selection[0] not in self.views:
            return
        kind, getter = self.views[selection[0]]
        self.rawbar.pack_forget()
        for tab in self.pages.tabs():
            self.pages.forget(tab)
        self.active_raw = kind == "hex"
        if self.active_raw:
            self.pages.add(self.hex_table, text="工程内容")
            self.rawbar.pack(fill="x", pady=3)
            self.address.delete(0, "end")
            self.address.insert(0, "0")
            self.show_hex()
        elif kind == "network":
            net = getter()
            self.table.set_data(*table_rows.network(net))
            self.pages.add(self.table, text="工程内容")
            self.write(pretty(net))
            self.pages.add(self.text_frame, text="详细内容")
            if net.get("layout"):
                self.pages.add(self.drawing, text="连接图")
                self.draw(net["layout"])
            self.pages.select(self.table)
        elif kind in ("overview", "variables", "data", "programs"):
            value = getter()
            if kind == "overview":
                headers, rows = ("项目", "值"), value
                detail = self.project.summary()
            elif kind == "variables":
                headers, rows = table_rows.variables(value)
                detail = pretty(value)
            elif kind == "programs":
                headers, rows = table_rows.record_table(value, ("name", "language", "kind"))
                detail = None
            else:
                headers, rows = (table_rows.properties(value) if isinstance(value, dict)
                                 else table_rows.record_table(value))
                detail = pretty(value)
            self.table.set_data(headers, rows)
            self.pages.add(self.table, text="工程内容")
            if detail is not None:
                self.write(detail)
                self.pages.add(self.text_frame, text="详细内容")
            self.pages.select(self.table)
        else:
            self.pages.add(self.text_frame, text="工程内容")
            self.write(getter())

    def show_hex(self, delta=0):
        if not self.project or not self.active_raw:
            return
        data = self.project.raw
        try:
            offset = int(self.address.get().strip(), 16)
        except ValueError:
            messagebox.showerror("偏移无效", "请输入十六进制数，例如 04A0。")
            return
        offset = max(0, min((len(data)-1)//16*16, offset + delta))
        self.address.delete(0, "end")
        self.address.insert(0, f"{offset:X}")
        rows = []
        for i in range(offset, min(offset + 1024, len(data)), 16):
            chunk = data[i:i+16]
            rows.append((f"{i:08X}", chunk.hex(" ").upper(),
                         "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)))
        self.hex_table.set_data(("字节偏移", "十六进制字节", "ASCII"), rows)

    def draw(self, layout):
        from ladder_draw import graph_positions
        positions = graph_positions(layout)
        c = self.canvas
        c.delete("all")
        for edge in layout['edges']:
            if edge['from'] not in positions or edge['to'] not in positions:
                continue
            x,y = positions[edge['from']]
            xx,yy = positions[edge['to']]
            mid = (x+xx)/2
            c.create_line(x,y,mid,y,mid,yy,xx,yy, fill="#3c5970", width=2)
        for node in layout['nodes']:
            x,y = positions[node['id']]
            if node['type'] == "junction":
                c.create_oval(x-4,y-4,x+4,y+4,fill="#365973",outline="")
                continue
            label = node.get("name") or node.get("operand") or ""
            kind = {"call":"调用","contact":"触点","coil":"线圈"}.get(node['type'],node['type'])
            if "variant" in node:
                kind += f" · {node['variant']}"
            text = c.create_text(x,y,text=f"{kind}\n{label}", width=150,justify="center",
                                 font=("Microsoft YaHei UI",9),fill="#172d3e")
            a,b,d,e = c.bbox(text)
            box = c.create_rectangle(a-6,b-3,d+6,e+3,fill="#eef5f9",outline="#577387")
            c.tag_lower(box,text)
        area = c.bbox("all")
        if area:
            c.configure(scrollregion=(area[0]-32,area[1]-32,area[2]+32,area[3]+32))
        c.xview_moveto(0)
        c.yview_moveto(0)

    def export(self):
        if not self.project:
            return
        path = filedialog.asksaveasfilename(initialfile=self.project.path.stem + "_解析.zip",
                    defaultextension=".zip", filetypes=[("解析包", "*.zip")], confirmoverwrite=False)
        if path:
            try:
                self.project.export(path)
                self.status.configure(text=f"解析包已保存到 {path}")
            except Exception as exc:
                messagebox.showerror("导出失败", str(exc), parent=self.root)


def run(path=None):
    root = tk.Tk()
    view = Viewer(root)
    if path:
        view.open(path)
    root.mainloop()

"""Small independent desktop launcher; closing it stops only its own viewer."""
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser
from web_preview import create_server
from control_guide import vendor_version

root = tk.Tk()
root.title('信捷 XJP 工程工具 · ' + vendor_version())
root.geometry('650x180')
server = None
url = None
path_var = tk.StringVar(value=sys.argv[1] if len(sys.argv) > 1 else '')
status = tk.StringVar(value='只读取 .xjp；不连接 PLC，不发送工程内容。')
def open_project():
    global server, url
    path = path_var.get()
    if not path:
        path = filedialog.askopenfilename(filetypes=[('信捷 XJP 工程', '*.xjp')])
        if not path: return
        path_var.set(path)
    try: candidate = create_server(Path(path))
    except Exception as error:
        status.set('未打开所选工程：' + str(error).splitlines()[0])
        messagebox.showerror('所选 XJP 未能打开', str(error)); return
    if server:
        server.shutdown(); server.server_close()
    server = candidate
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}/'
    status.set('查看器已启动：' + url + '（关闭此窗口将停止）')
    launch_browser()

def launch_browser():
    try:
        opened = webbrowser.open(url)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        status.set('服务已就绪，浏览器未自动打开；点击“复制画布地址”后粘贴到浏览器。')

def copy_address():
    if not url:
        messagebox.showinfo('尚未打开工程', '请先选择可读取的 .xjp 工程。'); return
    root.clipboard_clear(); root.clipboard_append(url)
    status.set('已复制画布地址：' + url)
def choose():
    path = filedialog.askopenfilename(filetypes=[('信捷 XJP 工程', '*.xjp')])
    if path: path_var.set(path)
def reopen():
    if url: launch_browser()
    else: open_project()
def close():
    if server:
        server.shutdown(); server.server_close()
    root.destroy()
frame = ttk.Frame(root, padding=16); frame.pack(fill='both', expand=True)
ttk.Entry(frame, textvariable=path_var, width=80).pack(fill='x', pady=(0, 12))
bar = ttk.Frame(frame); bar.pack(fill='x')
ttk.Button(bar, text='选择 XJP 工程', command=choose).pack(side='left')
ttk.Button(bar, text='打开独立画布', command=open_project).pack(side='left', padx=10)
ttk.Button(bar, text='重新打开画布', command=reopen).pack(side='left')
ttk.Button(bar, text='复制画布地址', command=copy_address).pack(side='left', padx=10)
ttk.Button(bar, text='关于', command=lambda: messagebox.showinfo('关于信捷 XJP 工程工具',
           f'制作依据：{vendor_version()}\n控件资料：本目录“控件用法.json”\n厂家手册：HSC02 1.8，第 4 章')).pack(side='left')
ttk.Label(frame, textvariable=status, wraplength=610).pack(anchor='w', pady=12)
root.protocol('WM_DELETE_WINDOW', close)
if path_var.get(): root.after(100, open_project)
root.mainloop()

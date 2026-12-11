"""No upload endpoint. Bind localhost only; source project remains read-only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import webbrowser
from reader import read_project

def create_server(project, port=0):
    report=read_project(project)
    payload=json.dumps(report,ensure_ascii=False).encode('utf-8')
    # The isolated browser may not share Windows fonts. Serve the same installed
    # project font over loopback so fallback fonts do not change glyph weight.
    fonts={}
    font_candidates=[Path('C:/Windows/Fonts/HarmonyOS_Sans_SC_Medium.ttf'),
                     Path('D:/HC_Touch_VPro/Configure/Enviorment/Font/HarmonyOS_Sans_SC_Medium.ttf')]
    for font in font_candidates:
        if font.is_file() and font.stat().st_size<=16*1024*1024:
            fonts['harmony-sc-medium']=font.read_bytes();break
    font_css=('@font-face{font-family:"HarmonyOS Sans SC Medium";src:url("/fonts/harmony-sc-medium.ttf") format("truetype");font-weight:100 900;font-style:normal;font-display:block}' if fonts else '').encode('utf-8')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            route=self.path.split('?',1)[0]
            if route=='/':body,mime=Path(__file__).with_name('viewer.html').read_bytes(),'text/html; charset=utf-8'
            elif route=='/data.json':body,mime=payload,'application/json; charset=utf-8'
            elif route=='/fonts.css':body,mime=font_css,'text/css; charset=utf-8'
            elif route=='/fonts/harmony-sc-medium.ttf' and fonts:body,mime=fonts['harmony-sc-medium'],'font/ttf'
            else:self.send_error(404);return
            self.send_response(200)
            self.send_header('Content-Type',mime)
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-src 'none'; object-src 'none'")
            self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers();self.wfile.write(body)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)

def serve(project, port=0, open_browser=False):
    server=create_server(project,port)
    url=f'http://127.0.0.1:{server.server_port}/'
    print(url,flush=True)
    if open_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

def gui():
    import sys
    import tkinter as tk
    import threading
    from tkinter import filedialog,messagebox
    root=tk.Tk();root.withdraw()
    path=sys.argv[1] if len(sys.argv)>1 else filedialog.askopenfilename(title='选择禾川 HMI 工程（只读）',filetypes=[('禾川 HMI','*.hmi')])
    if not path:root.destroy();return
    try:
        server=create_server(path)
    except Exception as error:
        messagebox.showerror('禾川 HMI 读取失败',str(error))
        root.destroy();return
    url=f'http://127.0.0.1:{server.server_port}/'
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    root.title('禾川 HMI · HC Touch VPro 1.3.68 · 本地服务控制');root.geometry('570x200');root.resizable(False,False)
    tk.Label(root,text='禾川 .hmi 独立画布已启动',font=('Microsoft YaHei',12,'bold')).pack(pady=(18,10))
    tk.Label(root,text=Path(path).name,wraplength=535).pack()
    tk.Label(root,text=url+'  ·  仅本机读取',foreground='#35546d').pack(pady=8)
    bar=tk.Frame(root);bar.pack(pady=8)
    tk.Button(bar,text='重新打开画布',command=lambda:webbrowser.open(url),width=16).pack(side='left',padx=8)
    def stop():
        server.shutdown();server.server_close();root.destroy()
    tk.Button(bar,text='停止本查看器',command=stop,width=16).pack(side='left',padx=8)
    root.protocol('WM_DELETE_WINDOW',stop);root.deiconify();webbrowser.open(url);root.mainloop()

if __name__=='__main__':
    from cli import main
    main()

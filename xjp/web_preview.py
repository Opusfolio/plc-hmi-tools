"""Read-only loopback canvas; all edits use the local writer/CLI into new copies."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import webbrowser
from xjp_reader import read_project
from control_guide import vendor_version


def create_server(project, port=0):
    report = read_project(project)
    if report.get('skipped'):
        raise ValueError('所选工程尚未读取成功，未生成画面：' + '；'.join(report.get('warnings', [])))
    payload = json.dumps(report, ensure_ascii=False).encode('utf-8')
    html_path = Path(__file__).with_name('viewer.html')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            if self.headers.get('Host', '').lower() != f'127.0.0.1:{self.server.server_port}':
                self.send_error(403); return
            route = self.path.split('?', 1)[0]
            if route in ('/', '/index.html'): body, mime = html_path.read_bytes(), 'text/html; charset=utf-8'
            elif route == '/data.json': body, mime = payload, 'application/json; charset=utf-8'
            else: self.send_error(404); return
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)
        def do_POST(self):
            self.send_error(405, 'Canvas is read-only; use the local writer to create a new copy')
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main():
    parser = argparse.ArgumentParser(description=f'信捷 XJP 本地只读核对画布 · 制作依据 {vendor_version()}')
    parser.add_argument('project', type=Path)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    server = create_server(args.project, args.port)
    url = f'http://127.0.0.1:{server.server_port}/'
    print(url, flush=True)
    if args.open: webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == '__main__': main()

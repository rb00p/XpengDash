import hashlib
import http.server
import queue
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8765
CLIENTS = set()
LOCK = threading.Lock()

INJECT = b"""<script>
(function(){
  const es = new EventSource('/__reload');
  es.onmessage = function(e){ if(e.data === 'reload') location.reload(); };
})();
</script>"""


def file_hash():
    try:
        return hashlib.sha256((ROOT / 'index.html').read_bytes()).hexdigest()
    except OSError:
        return ''


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/__reload':
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Accel-Buffering', 'no')
            self.end_headers()
            q = queue.Queue()
            with LOCK:
                CLIENTS.add(q)
            try:
                self.wfile.write(b': connected\n\n')
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(('data: ' + msg + '\n\n').encode())
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b': ping\n\n')
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with LOCK:
                    CLIENTS.discard(q)
            return

        name = 'index.html' if path in ('/', '') else path.lstrip('/')
        if name.endswith('.html'):
            target = (ROOT / name).resolve()
            if ROOT not in target.parents or not target.is_file():
                self.send_error(404)
                return
            content = target.read_bytes()
            lower = content.lower()
            idx = lower.rfind(b'</body>')
            content = content[:idx] + INJECT + content[idx:] if idx >= 0 else content + INJECT
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)
            return

        if path.endswith('.webmanifest'):
            target = (ROOT / path.lstrip('/')).resolve()
            if ROOT not in target.parents or not target.is_file():
                self.send_error(404)
                return
            content = target.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'application/manifest+json')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)
            return

        super().do_GET()

    def log_message(self, fmt, *args):
        pass


def watch():
    last = file_hash()
    while True:
        time.sleep(0.25)
        current = file_hash()
        if current != last:
            last = current
            with LOCK:
                for q in list(CLIENTS):
                    try:
                        q.put_nowait('reload')
                    except queue.Full:
                        pass


if __name__ == '__main__':
    threading.Thread(target=watch, daemon=True).start()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    server.serve_forever()

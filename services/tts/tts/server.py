"""HTTP side: the generated wav files and /health."""

from http.server import BaseHTTPRequestHandler
from pathlib import Path

from tts.config import OUT, READY


class Handler(BaseHTTPRequestHandler):
    """HTTP handler serving the generated wav files and the health check."""

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200 if READY.is_set() else 503, b"ok", "text/plain")
        f = OUT / Path(self.path).name  # file name only: prevents path traversal
        if f.suffix == ".wav" and f.exists():
            return self.reply(200, f.read_bytes(), "audio/wav")
        self.reply(404, b"not found", "text/plain")

    def reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

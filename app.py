"""PlugSun prototype server (Python standard library only).

    python3 app.py            then open http://127.0.0.1:8765
Optional: LLM_API_KEY, LLM_BASE_URL, LLM_MODEL for the LLM back-end; PLUGSUN_OFFLINE=1 to use cached sunshine data.
"""
import datetime
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import agents
import llm

HERE = os.path.dirname(os.path.abspath(__file__))


def _date(s):
    return datetime.date.fromisoformat(s) if s else datetime.date.today()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            with open(os.path.join(HERE, "static", "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html")
        elif url.path == "/api/watch":
            self._send(200, agents.watch_agent(_date(parse_qs(url.query).get("date", [""])[0])))
        elif url.path == "/api/status":
            self._send(200, {"llm": llm.enabled(), "offline": os.environ.get("PLUGSUN_OFFLINE") == "1"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/advise":
            return self._send(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self._send(200, agents.advise(req.get("text", ""), req.get("facts"), _date(req.get("date"))))
        except (ValueError, KeyError) as e:
            self._send(400, {"error": str(e)})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", sys.argv[1] if len(sys.argv) > 1 else 8765))
    host = os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    print("PlugSun adviser on http://%s:%d  (LLM back-end: %s)" % (host, port, "on" if llm.enabled() else "off, rule back-end"))
    ThreadingHTTPServer((host, port), Handler).serve_forever()

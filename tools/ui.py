import argparse
import ast
import hmac
import json
import secrets
import queue
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import hinge

PAGE = Path(__file__).with_name("ui.html")
lock = threading.Lock()
answers = queue.Queue()
stop = threading.Event()
state = {"running": False, "pending": None, "log": [], "cap": hinge.DEFAULT_CAP}
# Per-run secret. The page gets it embedded when served; every other route needs it, so a
# website open in another tab cannot start a run, answer prompts or rewrite prompts.txt.
TOKEN = secrets.token_urlsafe(32)
MAX_CAP = hinge.MAX_CAP


def say(msg):
    with lock:
        state["log"] = (state["log"] + [f"{time.strftime('%H:%M:%S')}  {msg}"])[-200:]


def pending(question):
    if question.startswith("comment: "):
        return {"kind": "comment", "suggestion": ast.literal_eval(question[9:question.rindex(" - enter")])}
    return {"kind": "decide", "question": question.removesuffix(" [y/n/q] ")}


def ask(question):
    with lock:
        state["pending"] = pending(question)
    answer = "q" if stop.is_set() else answers.get()
    with lock:
        state["pending"] = None
    say(f"answer: {answer or 'keep the comment'}")
    return answer


def start(opts):
    cap = int(opts["cap"])
    if not 1 <= cap <= MAX_CAP:
        raise ValueError(f"cap must be between 1 and {MAX_CAP}")
    with lock:
        if state["running"]:
            return
        state.update(running=True, cap=cap)
    stop.clear()
    while not answers.empty():
        answers.get_nowait()

    def work():
        try:
            hinge.run(cap, opts["source"], bool(opts["full"]), bool(opts["auto"]), opts["provider"],
                      ask=ask, say=say, stopped=stop.is_set)
        except hinge.Stop as e:
            say(f"stopped: {e}")
        except Exception as e:
            say(f"error: {e!r}")
        finally:
            with lock:
                state.update(running=False, pending=None)
            say("run ended")

    threading.Thread(target=work, daemon=True).start()


def prompts_error(text):
    for line in text.splitlines():
        if line.strip() and not (line.strip().isascii() and line.strip().isprintable()):
            return f"not printable ASCII: {line.strip()!r}"
    return None


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def allowed_hosts(port):
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


def page(token=None):
    meta = (f'<meta name="hinge-token" content="{token or TOKEN}">\n'
            f'  <meta name="hinge-cap" content="{hinge.DEFAULT_CAP}" data-max="{MAX_CAP}">')
    return PAGE.read_text(encoding="utf-8").replace("</head>", f"  {meta}\n</head>", 1).encode()


class Handler(BaseHTTPRequestHandler):
    def guard(self, post=False):
        """Return an error reply tuple if this request should be refused, else None."""
        port = self.server.server_address[1]
        hosts = allowed_hosts(port)
        # Host check stops DNS rebinding (evil.com resolving to 127.0.0.1 and reading the page).
        if self.headers.get("Host") not in hosts:
            return {"error": "bad host"}, 403
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc not in hosts:
            return {"error": "bad origin"}, 403
        if urlsplit(self.path).path == "/" and not post:
            return None
        sent = self.headers.get("X-Hinge-Token") or parse_qs(urlsplit(self.path).query).get("k", [""])[0]
        if not hmac.compare_digest(sent.encode(), TOKEN.encode()):
            return {"error": "missing or wrong token"}, 403
        if post and self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return {"error": "expected application/json"}, 415
        return None

    def reply(self, body, kind="application/json", code=200):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        refused = self.guard()
        if refused:
            body, code = refused
            return self.reply(body, code=code)
        path = urlsplit(self.path).path
        if path == "/":
            self.reply(page(), "text/html; charset=utf-8")
        elif path == "/frame.png":
            try:
                self.reply(hinge.screen(), "image/png")
            except Exception as e:
                self.reply({"error": str(e)}, code=503)
        elif path == "/state":
            with lock:
                self.reply({**state, "today": hinge.liked_today(), "max_cap": MAX_CAP})
        elif path == "/prompts":
            self.reply({"text": hinge.COMMENTS.read_text(encoding="utf-8")})
        else:
            self.reply({"error": "not found"}, code=404)

    def do_POST(self):
        refused = self.guard(post=True)
        if refused:
            body, code = refused
            return self.reply(body, code=code)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self.reply({"error": "bad json"}, code=400)
        if self.path == "/start":
            try:
                start(body)
            except (KeyError, TypeError, ValueError) as e:
                return self.reply({"error": str(e)}, code=400)
        elif self.path == "/answer":
            answers.put(str(body.get("answer", "")))
        elif self.path == "/stop":
            stop.set()
            answers.put("q")
        elif self.path == "/prompts":
            error = prompts_error(body.get("text", ""))
            if error:
                return self.reply({"error": error}, code=400)
            hinge.COMMENTS.write_text(body["text"].strip() + "\n", encoding="utf-8", newline="\n")
        else:
            return self.reply({"error": "not found"}, code=404)
        self.reply({"ok": True})

    def log_message(self, *args):
        pass


def main():
    p = argparse.ArgumentParser(description="Local web front end for hinge.py run")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    server = Server(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"hinge ui on {url} - ctrl+c to quit", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stop.set()
        answers.put("q")


if __name__ == "__main__":
    main()

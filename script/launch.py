"""Local launcher. The root launch.py shortcut runs this file via runpy."""

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from job_store import Store, Problem, now
from runtime import browser_lock, diagnostic
from urllib.request import urlopen

HOST, PORT = "127.0.0.1", 5000
LOCAL = f"http://{HOST}:{PORT}"
ORIGINS = {LOCAL, "https://automationclipboard.netlify.app"}
ROUTES = {
    "/run": "run",
    "/run-housecall": "housecall",
    "/run-reschedule": "reschedule",
    "/run-cancel": "cancel",
    "/open-smart-assign": "availability",
}
ASSETS = {"index.html", "maps.jpg", "mylogo.jpg", "housecall.jpg", "montserrat.black.ttf"}


def desktop_page(page):
    """Supply optional browser integrations only to the local desktop page."""
    config = BASE.parent / ".env.local"
    keys = ("GEMINI_API_KEY", "GROQ_API_KEY", "GOOGLE_PLACES_API_KEY")
    settings = {}
    if config.is_file():
        for line in config.read_text(encoding="utf8").splitlines():
            name, _, value = line.partition("=")
            if name in keys:
                settings[name] = value.strip()
    values = {name: os.getenv(name, settings.get(name, "")) for name in keys}
    payload = json.dumps(values).replace("<", "\\u003c").encode()
    return page.replace(b"const localKeys = {};", b"const localKeys = " + payload + b";", 1)


def public(j):
    return {
        k: v
        for k, v in j.items()
        if k not in ("destination", "message", "handle", "revisions", "customer_tab", "generation")
    }


class LauncherHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, obj, mime="application/json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Clipboard")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        self.connection.settimeout(6)
        url = urlsplit(self.path)
        path = url.path
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != f"{HOST}:{PORT}" or origin and origin not in ORIGINS:
            return self.reply(403, {})
        if self.command == "OPTIONS":
            return self.reply(204, b"")
        if self.command == "GET" and path in {"/" + a for a in ASSETS}:
            import mimetypes

            data = (BASE.parent / "automationsystem" / path[1:]).read_bytes()
            if path == "/index.html" and origin in (None, LOCAL):
                data = desktop_page(data)
            return self.reply(
                200,
                data,
                mimetypes.guess_type(path)[0] or "application/octet-stream",
            )
        if self.command == "GET" and path == "/":
            return self.reply(200, dict(launcher="Clipboard2", status="ok", **self.server.health))
        if self.headers.get("X-Clipboard") != "2":
            return self.reply(403, {})
        store = self.server.store
        if self.command == "GET":
            if path == "/jobs":
                since = int(parse_qs(url.query).get("since", ["0"])[0])
                stamp = now()
                return self.reply(200, dict(cursor=stamp, jobs=[public(j) for j in store.recent(since)]))
            if path.startswith("/jobs/"):
                return self.reply(200, public(store.get(path.split("/")[-1])))
        elif origin in ORIGINS and self.headers.get_content_type() == "application/json":
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 65536:
                return self.reply(400, {})
            body = json.loads(self.rfile.read(n))
            if not isinstance(body, dict):
                return self.reply(400, {})
            if path in ROUTES:
                return self.reply(202, public(store.accept(body, ROUTES[path])))
            if path == "/control":
                jid, action = body.get("id", ""), body.get("action", "")
                if not isinstance(jid, str) or not isinstance(action, str):
                    return self.reply(400, {})
                if action == "view":
                    from browser_manager import view

                    view(store.get(jid))
                    return self.reply(200, {"status": "ok"})
                return self.reply(200, public(store.control(jid, action, body.get("patch"))))
        return self.reply(404, {})

    def handle_request(self):
        try:
            self.dispatch()
        except Problem as exc:
            self.reply(422 if exc.info["category"] == "INPUT" else 409, exc.info)
        except (ValueError, TypeError, OverflowError):
            self.reply(400, {"message": "Invalid request."})
        except (BrokenPipeError, ConnectionResetError):
            return
        except OSError:
            self.reply(503, {"message": "Local browser or launcher unavailable."})
        except Exception as exc:
            diagnostic({"op": "http"}, exc=exc)
            self.reply(500, {"message": "Launcher error. Check progress before continuing."})

    do_OPTIONS = do_GET = do_POST = handle_request


def probe(url, key):
    try:
        with urlopen(url, timeout=0.7) as response:
            return json.load(response).get(key)
    except (ValueError, OSError, AttributeError):
        return None


def health_loop(server, done):
    while not done.is_set():
        try:
            server.health.update(
                browser=bool(probe("http://127.0.0.1:9222/json/version", "Browser")),
                busy=bool(server.store.active()),
                worker=server.coordinator.is_alive(),
            )
        except Exception as exc:
            diagnostic({"op": "health"}, exc=exc)
        done.wait(3)


def supervise_job(store, j, done):
    with browser_lock(store.path.parent) as available:
        if not available:
            return  # A surviving worker owns Chrome.
        latest = store.get(j["id"])
        if latest["generation"] != j["generation"]:
            return
        if latest["state"] != "QUEUED":
            store.interrupted(j["id"], generation=j["generation"])
            return
    seconds = 165 if j["op"] == "availability" else 420
    code = "WORKER_INTERRUPTED"
    child = None
    try:
        child = subprocess.Popen(
            [sys.executable, "-B", str(BASE / "worker.py"), j["id"], j["generation"], str(seconds)],
            cwd=BASE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + seconds + 3
        while child.poll() is None:
            if done.wait(0.25) or time.monotonic() > deadline:
                code = "SHUTDOWN" if done.is_set() else "DEADLINE"
                break
        if child.returncode == 124:
            code = "DEADLINE"
    finally:
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
        store.interrupted(j["id"], code, j["generation"])
        diagnostic(store.get(j["id"]))


def coordinate(server, done):
    while not done.wait(0.2):
        try:
            j = server.store.active()
            if j:
                supervise_job(server.store, j, done)
        except Exception as exc:
            diagnostic({"op": "coordinator"}, exc=exc)
            done.wait(1)


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        import socket

        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve():
    if probe(LOCAL + "/", "launcher") == "Clipboard2":
        print("Clipboard already running.", LOCAL + "/index.html", flush=True)
        return
    try:
        server = LocalServer((HOST, PORT), LauncherHandler)
    except OSError:
        print(
            (
                "Clipboard already running."
                if probe(LOCAL + "/", "launcher") == "Clipboard2"
                else "Port 5000 unavailable. Check the existing listener."
            ),
            flush=True,
        )
        return
    server.store = Store()
    server.health = {}
    done = threading.Event()
    with browser_lock() as available:
        old = server.store.active()
        if available and old:
            server.store.interrupted(old["id"], "RESTART")
    server.coordinator = threading.Thread(target=coordinate, args=(server, done), daemon=True)
    server.coordinator.start()
    threading.Thread(target=health_loop, args=(server, done), daemon=True).start()
    print("Automation Clipboard V2", LOCAL + "/index.html", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        done.set()
        server.coordinator.join(7)
        server.server_close()


def main():
    if "--serve" in sys.argv:
        serve()
        return
    for attempt in range(3):
        child = None
        try:
            child = subprocess.Popen([sys.executable, "-B", str(BASE / "launch.py"), "--serve"])
            if child.wait() in (0, 130, -1073741510, 3221225786):
                return
            print("Launcher stopped unexpectedly.", flush=True)
            if attempt < 2:
                time.sleep(2**attempt)
        except KeyboardInterrupt:
            if child and child.poll() is None:
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.terminate()
            return
    print("Restart limit reached. Check local diagnostics.")


if __name__ == "__main__":
    main()

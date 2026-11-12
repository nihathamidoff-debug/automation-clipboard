import subprocess
import sys
import os
import json
from http.server import HTTPServer, BaseHTTPRequestHandler

PORT = 5000
HOST = "127.0.0.1"

SCRIPT_DIR            = os.path.dirname(os.path.abspath(__file__))
SCRIPT_PATH           = os.path.join(SCRIPT_DIR, "script.py")
HOUSECALL_SCRIPT_PATH = os.path.join(SCRIPT_DIR, "housecallscript.py")
SMART_SCRIPT_PATH     = os.path.join(SCRIPT_DIR, "smart_assign.py")
AVAILABILITY_PATH     = os.path.join(SCRIPT_DIR, "availability_api.py")
FREE_WINDOWS_FILE     = os.path.join(SCRIPT_DIR, "free_windows.json")

current_process           = None
housecall_current_process = None
smart_current_process     = None
avail_current_process     = None


class LauncherHandler(BaseHTTPRequestHandler):

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code, data):
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def _read_body(self):
        """Read + parse JSON body. Returns {} on any error."""
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n <= 0:
                return {}
            raw = self.rfile.read(n).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
        except Exception as e:
            print(f"[_read_body] error: {e}")
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    # ─────────── GET ───────────
    def do_GET(self):
        if self.path == "/get-free-windows":
            if not os.path.exists(FREE_WINDOWS_FILE):
                self._json(200, {"status": "pending"})
                return
            try:
                with open(FREE_WINDOWS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._json(200, data)
            except Exception as e:
                self._json(500, {"status": "error", "message": str(e)})
            return

        self._json(200, {"status": "ok", "message": "Launcher running"})

    # ─────────── POST ───────────
    def _running(self, proc):
        return proc is not None and proc.poll() is None

    def _spawn(self, script_path, env_extra=None):
        if not os.path.exists(script_path):
            return None, {
                "status": "error",
                "message": f"File not found: {os.path.basename(script_path)}"
            }
        env = os.environ.copy()
        if env_extra:
            env.update({k: str(v) for k, v in env_extra.items()})
        try:
            print("\n" + "=" * 60)
            print(f"LAUNCHING: {os.path.basename(script_path)}")
            if env_extra:
                print(f"  ENV: {env_extra}")
            print("=" * 60)
            proc = subprocess.Popen(
                [sys.executable, "-u", script_path],
                cwd=SCRIPT_DIR,
                env=env
            )
            print(f"PID: {proc.pid}")
            return proc, {"status": "started", "pid": proc.pid}
        except Exception as e:
            print(f"ERROR: {e}")
            return None, {"status": "error", "message": str(e)}

    def do_POST(self):
        global current_process, housecall_current_process, smart_current_process, avail_current_process

        # -------- /run --------
        if self.path == "/run":
            if self._running(current_process):
                self._json(200, {"status": "already_running"})
                return
            current_process = None
            proc, payload = self._spawn(SCRIPT_PATH)
            current_process = proc
            self._json(200 if proc else 500, payload)
            return

        # -------- /run-housecall --------
        if self.path == "/run-housecall":
            if self._running(housecall_current_process):
                self._json(200, {"status": "already_running"})
                return
            housecall_current_process = None
            proc, payload = self._spawn(HOUSECALL_SCRIPT_PATH)
            housecall_current_process = proc
            self._json(200 if proc else 500, payload)
            return

        # -------- /run-smart-assign --------
        if self.path == "/run-smart-assign":
            if self._running(smart_current_process):
                self._json(200, {"status": "already_running"})
                return
            smart_current_process = None
            proc, payload = self._spawn(SMART_SCRIPT_PATH)
            smart_current_process = proc
            self._json(200 if proc else 500, payload)
            return

        # -------- /open-smart-assign --------
        if self.path == "/open-smart-assign":
            if self._running(avail_current_process):
                self._json(200, {"status": "already_running"})
                return
            avail_current_process = None

            body = self._read_body()   # ← bu sətir əskik idi
            env_extra = {
                "SMART_ZIP":      body.get("zip_code", ""),
                "SMART_DATE":     body.get("date", ""),
                "SMART_MODE":     body.get("mode", "maps"),
                "SMART_TECH":     body.get("tech", ""),
                "SMART_IS_TODAY": "true" if body.get("is_today") else "false",
            }
            proc, payload = self._spawn(AVAILABILITY_PATH, env_extra)
            avail_current_process = proc
            self._json(200 if proc else 500, payload)
            return

        # -------- /clear-free-windows --------
        if self.path == "/clear-free-windows":
            try:
                if os.path.exists(FREE_WINDOWS_FILE):
                    os.remove(FREE_WINDOWS_FILE)
                    print(f"✓ Cleared {FREE_WINDOWS_FILE}")
            except Exception as e:
                print(f"⚠ Could not clear: {e}")
            self._json(200, {"status": "cleared"})
            return

        self._json(404, {"status": "error", "message": "Not found"})


def main():
    server = HTTPServer((HOST, PORT), LauncherHandler)
    print("=" * 60)
    print("Selenium Launcher")
    print("=" * 60)
    print(f"Listening:  http://{HOST}:{PORT}")
    print(f"  POST  /run")
    print(f"  POST  /run-housecall")
    print(f"  POST  /run-smart-assign")
    print(f"  POST  /open-smart-assign")
    print(f"  POST  /clear-free-windows")
    print(f"  GET   /get-free-windows")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()

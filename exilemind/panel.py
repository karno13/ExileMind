"""Local control panel. Run with python -m exilemind.panel."""
import json
import sqlite3
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .paths import PROJECT_ROOT, RESEARCH_DB_PATH, LOCAL_REPORTS_DIR
from .runner import NightRunner


class Controller:
    def __init__(self, runner):
        self.runner = runner
        self.lock = threading.RLock()
        self.process = None

    def status(self):
        with self.lock:
            data = self.runner.get_status()
            if not (data.get("active_process") or {}).get("alive"):
                data["active_process"] = None
            code = self.process.poll() if self.process else None
            data["busy"] = bool(data["active_process"] or
                                (self.process and code is None))
            data["exit_code"] = code
            data["rows"] = []
            if data["run"]:
                conn = sqlite3.connect(self.runner.db_path.as_uri() + "?mode=ro", uri=True)
                try:
                    conn.row_factory = sqlite3.Row
                    data["rows"] = [dict(row) for row in conn.execute("""
                        SELECT candidate_label, is_baseline, combined_dps, mana_per_sec, total_ehp
                        FROM jobs JOIN results USING(job_id)
                        WHERE jobs.run_id=? AND eval_status='ok' AND combined_dps IS NOT NULL
                        ORDER BY is_baseline DESC, combined_dps DESC LIMIT 11
                    """, (data["run"]["run_id"],))]
                finally:
                    conn.close()
            return data

    def action(self, command, budget):
        with self.lock:
            state = self.status()
            run = state["run"]
            if command == "stop" and state["active_process"]:
                self.runner.request_stop(wait_seconds=0)
                return "Wysłano prośbę o pauzę."
            if state["busy"]:
                raise ValueError("Obliczenia już trwają.")
            if command == "report" and run:
                folder = LOCAL_REPORTS_DIR / "panel"
                self.runner.generate_report(run_id=run["run_id"], output_dir=folder)
                return str(folder.relative_to(PROJECT_ROOT))
            if command == "run" and budget in ("60", "600", "3600", "28800"):
                args = ["run", "--budget-seconds", budget]
            elif command == "resume" and run and run["status"] in ("paused", "stopped", "running", "failed"):
                args = ["resume", "--run-id", run["run_id"]]
            else:
                raise ValueError("Akcja niedostępna dla tej sesji.")
            db = self.runner.db_path
            db.parent.mkdir(exist_ok=True, parents=True)
            with (db.parent / "panel.log").open("ab") as log:
                self.process = subprocess.Popen(
                    [sys.executable, "-m", "exilemind", *args, "--db", str(db)],
                    cwd=PROJECT_ROOT, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=0x208 if sys.platform == "win32" else 0,
                    start_new_session=sys.platform != "win32")
            return "Uruchomiono silnik."


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, code=200, mime="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_panel(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host:
            return self.reply({}, 403)
        controller = self.server.controller
        if self.command == "POST":
            if self.headers.get("Origin") != "http://" + host or self.headers.get("X-Panel") != "1":
                return self.reply({}, 403)
            message = controller.action(self.path[1:], self.headers.get("X-Budget"))
            return self.reply({"message": message})
        if self.path == "/status":
            return self.reply(controller.status())
        files = {"/": ("panel.html", "text/html"), "/panel.js": ("panel.js", "text/javascript"),
                 "/panel.css": ("panel.css", "text/css")}
        if self.path not in files:
            return self.reply({}, 404)
        name, mime = files[self.path]
        self.reply(Path(__file__).with_name(name).read_bytes(), mime=mime)

    def do_GET(self):
        try:
            self.handle_panel()
        except ValueError as exc:
            self.reply({"message": str(exc)}, 409)
        except Exception as exc:
            self.reply({"message": str(exc)}, 500)

    do_POST = do_GET


def serve(port=8765):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.controller = Controller(NightRunner(db_path=RESEARCH_DB_PATH))
    return server


if __name__ == "__main__":
    with serve() as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        webbrowser.open(url)
        server.serve_forever()

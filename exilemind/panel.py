"""Local control panel with Optimization & Knowledge Base tabs. Run with python -m exilemind.panel."""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .knowledge.db import KnowledgeDatabase
from .knowledge.inventory import detect_pob2_versions
from .knowledge.schema import CATEGORY_SPECS
from .paths import LOCAL_REPORTS_DIR, POB2_ROOT, PROJECT_ROOT, RESEARCH_DB_PATH
from .runner import NightRunner


class Controller:
    def __init__(self, runner: NightRunner, knowledge_db_path: Path | None = None, pob_root: Path = POB2_ROOT):
        self.runner = runner
        self.pob_root = Path(pob_root).resolve()
        self.knowledge_db_path = (
            Path(knowledge_db_path).resolve()
            if knowledge_db_path is not None
            else (self.runner.db_path.resolve().parent / "knowledge.sqlite3")
        )
        self.lock = threading.RLock()
        self.process: subprocess.Popen[bytes] | None = None
        self.kb_process: subprocess.Popen[bytes] | None = None

    def status(self):
        with self.lock:
            data = self.runner.get_status()
            if not (data.get("active_process") or {}).get("alive"):
                data["active_process"] = None
            code = self.process.poll() if self.process else None
            data["busy"] = bool(data["active_process"] or (self.process and code is None))
            data["exit_code"] = code
            data["rows"] = []
            if data["run"]:
                conn = sqlite3.connect(self.runner.db_path.as_uri() + "?mode=ro", uri=True)
                try:
                    conn.row_factory = sqlite3.Row
                    data["rows"] = [
                        dict(row)
                        for row in conn.execute(
                            """
                            SELECT candidate_label, is_baseline, combined_dps, mana_per_sec, total_ehp
                            FROM jobs JOIN results USING(job_id)
                            WHERE jobs.run_id=? AND eval_status='ok' AND combined_dps IS NOT NULL
                            ORDER BY is_baseline DESC, combined_dps DESC LIMIT 11
                            """,
                            (data["run"]["run_id"],),
                        )
                    ]
                finally:
                    conn.close()
            return data

    def action(self, command, budget):
        with self.lock:
            if command == "knowledge/import":
                return self.start_knowledge_import()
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
                    cwd=PROJECT_ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=0x208 if sys.platform == "win32" else 0,
                    start_new_session=sys.platform != "win32",
                )
            return "Uruchomiono silnik."

    def start_knowledge_import(self) -> str:
        with self.lock:
            kb_code = self.kb_process.poll() if self.kb_process else 0
            if self.kb_process is not None and kb_code is None:
                raise ValueError("Import bazy wiedzy już trwa w tle.")
            self.knowledge_db_path.parent.mkdir(exist_ok=True, parents=True)
            log_file = self.knowledge_db_path.parent / "knowledge_import.log"
            with log_file.open("ab") as log:
                self.kb_process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "exilemind",
                        "--pob-root",
                        str(self.pob_root),
                        "knowledge",
                        "import",
                        "--db",
                        str(self.knowledge_db_path),
                    ],
                    cwd=PROJECT_ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=0x208 if sys.platform == "win32" else 0,
                    start_new_session=sys.platform != "win32",
                )
            return "Uruchomiono import bazy wiedzy w tle."

    def knowledge_status(self) -> dict:
        with self.lock:
            kb_code = self.kb_process.poll() if self.kb_process else None
            kb_busy = bool(self.kb_process and kb_code is None)

        if not self.knowledge_db_path.is_file():
            vers = detect_pob2_versions(self.pob_root)
            empty_cats = [
                {
                    "category": s.slug,
                    "label_en": s.label_en,
                    "label_pl": s.label_pl,
                    "group": s.group_name,
                    "pob2_availability": s.pob2_availability,
                    "count": 0,
                    "complete_count": 0,
                    "partial_count": 0,
                }
                for s in CATEGORY_SPECS
            ]
            return {
                "db_exists": False,
                "db_path": str(self.knowledge_db_path),
                "db_size_bytes": 0,
                "kb_busy": kb_busy,
                "kb_exit_code": kb_code,
                "fts5_enabled": False,
                "latest_snapshot": None,
                "vendor_versions": vers,
                "totals": {
                    "active_entities": 0,
                    "complete_entities": 0,
                    "partial_or_legacy_entities": 0,
                    "entity_completeness_ratio": 0.0,
                    "categories_defined": len(empty_cats),
                    "categories_populated": 0,
                    "total_relations": 0,
                    "direct_relations": 0,
                    "inferred_relations": 0,
                },
                "categories": empty_cats,
                "recent_errors": [],
                "diff": {
                    "snapshot_id": None,
                    "counts_by_change_type": {"added": 0, "modified": 0, "removed": 0},
                    "entries": [],
                },
                "coverage_disclaimer": (
                    "Baza wiedzy nie została jeszcze zainicjalizowana. Kliknij Importuj bazę PoB2."
                ),
            }

        with KnowledgeDatabase(db_path=self.knowledge_db_path, readonly=True) as db:
            summary = db.get_status_summary()
            diff = db.get_diff_report(limit=25)
        summary["db_exists"] = True
        summary["kb_busy"] = kb_busy
        summary["kb_exit_code"] = kb_code
        summary["diff"] = diff
        return summary

    def knowledge_search(self, query: str, category: str | None = None, limit: int = 30) -> dict:
        if not self.knowledge_db_path.is_file():
            return {"query": query, "category_filter": category, "engine": "none", "elapsed_ms": 0.0, "count": 0, "results": []}
        with KnowledgeDatabase(db_path=self.knowledge_db_path, readonly=True) as db:
            return db.search(query=query, category=category or None, limit=limit)

    def knowledge_entity(self, entity_id: str) -> dict | None:
        if not self.knowledge_db_path.is_file() or not entity_id:
            return None
        with KnowledgeDatabase(db_path=self.knowledge_db_path, readonly=True) as db:
            entity = db.inspect_entity(entity_id, include_raw=False)
            if entity is None:
                return None
            relations = db.get_relations(entity["entity_id"], limit=80)
        return {"entity": entity, "relations": relations}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def reply(self, body, code=200, mime="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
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
        controller: Controller = self.server.controller
        parsed = urlsplit(self.path)
        route = parsed.path
        qs = parse_qs(parsed.query)

        if self.command == "POST":
            if self.headers.get("Origin") != "http://" + host or self.headers.get("X-Panel") != "1":
                return self.reply({}, 403)
            if route == "/characters":
                from .characters import CharacterStore
                from .characters.service import dispatch

                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 18 * 1024 * 1024:
                    return self.reply({"message": "Invalid request size"}, 413)
                data = json.loads(self.rfile.read(size))
                with CharacterStore() as store:
                    payload = dispatch(store, data, controller.knowledge_db_path)
                return self.reply(payload)
            message = controller.action(route.lstrip("/"), self.headers.get("X-Budget"))
            return self.reply({"message": message})

        if route == "/status":
            return self.reply(controller.status())
        if route == "/knowledge/status":
            return self.reply(controller.knowledge_status())
        if route == "/knowledge/search":
            q = (qs.get("q") or [""])[0]
            cat = (qs.get("category") or [""])[0] or None
            try:
                lim = int((qs.get("limit") or ["30"])[0])
            except ValueError:
                lim = 30
            return self.reply(controller.knowledge_search(query=q, category=cat, limit=lim))
        if route == "/knowledge/explore":
            from .knowledge.e04b import explore

            view, subject, target = ((qs.get(key) or [""])[0] for key in ("view", "subject", "target"))
            with KnowledgeDatabase(controller.knowledge_db_path, readonly=True) as db:
                return self.reply(explore(db, view, subject, target))

        if route == "/knowledge/entity":
            eid = (qs.get("id") or [""])[0]
            detail = controller.knowledge_entity(eid)
            if detail is None:
                return self.reply({"message": "Nie znaleziono encji."}, 404)
            return self.reply(detail)

        files = {
            "/": ("panel.html", "text/html"),
            "/panel.js": ("panel.js", "text/javascript"),
            "/ranger.png": ("ranger.png", "image/png"),
            "/panel.css": ("panel.css", "text/css"),
        }
        if route not in files:
            return self.reply({}, 404)
        name, mime = files[route]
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

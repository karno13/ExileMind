import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from exilemind.panel import Controller, NightRunner, serve


class PanelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.panel = Controller(NightRunner(db_path=Path(tmp.name) / "test.db"))

    @patch("exilemind.panel.subprocess.Popen")
    def test_controls(self, launch):
        launch.return_value.poll.return_value = None
        self.panel.action("run", "60")
        with self.assertRaises(ValueError):
            self.panel.action("run", "60")
        launch.assert_called_once()
        runner = self.panel.runner
        runner.controls.write_pid("test")
        try:
            self.panel.action("stop", None)
            self.assertTrue(runner.controls.is_stop_requested())
        finally:
            runner.controls.clear_stop()
        launch.return_value.poll.return_value = 0
        with patch.object(self.panel, "status", return_value={
                "busy": False, "run": {"status": "stopped", "run_id": "test"}}):
            self.panel.action("resume", None)
        self.assertIn("resume", launch.call_args.args[0])

    def test_local_http(self):
        with serve(0) as server:
            server.controller = self.panel
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                conn = HTTPConnection(*server.server_address, timeout=3)
                for path in ("/", "/panel.js", "/panel.css", "/ranger.png", "/status"):
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    body = response.read()
                    if path == "/ranger.png":
                        self.assertEqual(response.getheader("Content-Type").split(";")[0], "image/png")
                        self.assertTrue(body.startswith(bytes.fromhex("89504e470d0a1a0a")))
                self.assertEqual(json.loads(body)["rows"], [])
                from exilemind.characters import CharacterStore

                headers = {"Origin": f"http://127.0.0.1:{server.server_port}", "X-Panel": "1"}
                with tempfile.TemporaryDirectory() as temp, patch(
                    "exilemind.characters.CharacterStore",
                    side_effect=lambda: CharacterStore(Path(temp) / "characters.db"),
                ):
                    source = '<PathOfBuilding2><Build level="20"/></PathOfBuilding2>'
                    conn.request("POST", "/characters", json.dumps({"action": "import", "source": source}), headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    character = json.loads(response.read())["character"]
                    self.assertEqual(character["character_level"], 20)
                    conn.request("POST", "/characters", json.dumps({
                        "action": "export", "id": character["character_id"], "version": 1,
                    }), headers)
                    self.assertEqual(json.loads(conn.getresponse().read())["content"], source)
                for method, headers in [("POST", {}), ("GET", {"Host": "invalid"})]:
                    conn.request(method, "/run", headers=headers)
                    self.assertEqual(conn.getresponse().status, 403)
                conn.close()
            finally:
                server.shutdown()
                thread.join()

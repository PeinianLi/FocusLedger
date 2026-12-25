"""The normal suite needs no microphone, model files, network, or optional voice package."""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from focusledger.config import build_default_config
from focusledger.server.app import create_server
from focusledger.services import dictation


class DictationTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        cfg = build_default_config(Path(root.name))
        self.server = create_server(cfg, date.today())
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.voice = self.server.dictation
        self.addCleanup(self.voice._clear)
        self.model = MagicMock()
        self.model.is_ready.return_value = False
        self.model.get_result.return_value = "测试 English"
        loader = patch.object(dictation, "_load_recognizer", return_value=self.model)
        self.load = loader.start()
        self.addCleanup(loader.stop)
        self.base = self.server.url.rstrip("/")

    def post(self, action, token="", data=b"", status=200, **headers):
        values = {
            "Origin": self.base,
            "Content-Type": "application/octet-stream",
            "X-Dictation-Action": action,
            "X-Dictation-Token": token,
            **headers,
        }
        request = urllib.request.Request(self.base + "/api/analyst/dictation", data=data, headers=values)
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, status)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return json.load(response)

    def test_incremental_audio_and_final_tail(self):
        self.load.assert_not_called()
        token = self.post("start")["token"]
        self.assertEqual(self.post("audio", token, b"\x00\x80\x00\x40"), {"text": "测试 English"})
        wave = self.model.create_stream.return_value.accept_waveform
        self.assertEqual(wave.call_args.args[0], 16000)
        self.assertEqual(list(wave.call_args.args[1]), [-1, 0.5])
        self.assertEqual(self.post("finish", token, b"\x00\x00")["text"], "测试 English")
        self.assertGreaterEqual(len(wave.call_args.args[1]), 16000)
        self.assertIsNone(self.voice.stream)
        self.post("finish", token, status=409)
        self.assertFalse(self.server.analyst_jobs._jobs)
        self.assertFalse(self.server.config.database_path.exists())

    def test_no_cross_origin_or_invalid_payloads(self):
        self.post("start", Origin="https://example.org", status=403)
        self.post("start", Origin="", status=403)
        self.post("start", Host="example.org", status=403)
        self.post("start", status=415, **{"Content-Type": "text/plain"})
        self.post("start", data=b"xx", status=400)
        self.post("audio", "a" * 32, b"x", status=400)
        self.post("audio", "a" * 32, b"x" * (dictation.MAX_CHUNK + 2), status=413)
        self.post("audio", "a" * 32, b"xx", status=409)
        self.load.assert_not_called()

    def test_portless_origin_requires_same_origin_browser_metadata(self):
        origin = self.base.rsplit(":", 1)[0]
        headers = {"Origin": origin, "Sec-Fetch-Site": "same-origin"}
        self.post("start", Origin=origin, status=403)
        for site in ("cross-site", "same-site", "none"):
            self.post("start", status=403, **{**headers, "Sec-Fetch-Site": site})
        for foreign in (
            "null",
            "",
            "https://127.0.0.1",
            "http://localhost",
            "http://127.0.0.1:80",
            "http://127.0.0.1.example.org",
            "http://[::1]",
        ):
            self.post("start", status=403, **{**headers, "Origin": foreign})
        self.load.assert_not_called()
        token = self.post("start", **headers)["token"]
        self.post("audio", token, b"xx", **headers)
        self.assertEqual(self.post("finish", token, **headers), {"text": "测试 English"})

    def test_portless_origin_on_analyst_and_sensor_posts(self):
        def post(route, body, origin, site):
            headers = {"Content-Type": "application/json", "Origin": origin, "Sec-Fetch-Site": site}
            req = urllib.request.Request(self.base + route, data=json.dumps(body).encode(), headers=headers)
            try:
                resp = urllib.request.urlopen(req, timeout=5)
            except urllib.error.HTTPError as exc:
                resp = exc
            with resp:
                return resp.status

        origin = self.base.rsplit(":", 1)[0]
        ask = "/api/analyst/ask"
        switch = "/api/sensors/mail/permission"
        with (
            patch.object(self.server.analyst_jobs, "start", return_value={"status": "running"}) as start,
            patch.object(self.server.sensors, "command", return_value={}) as command,
        ):
            for route in (ask, switch):
                for site in ("same-site", "cross-site"):
                    self.assertEqual(post(route, {"question": "测试"}, origin, site), 403)
                self.assertEqual(post(route, {"question": "测试"}, origin + ":80", "same-origin"), 403)
            start.assert_not_called()
            command.assert_not_called()
            self.assertEqual(post(ask, {"question": "测试"}, origin, "same-origin"), 202)
            self.assertEqual(
                post(switch, {"name": "analyst", "enabled": False}, origin, "same-origin"), 200
            )
            start.assert_called_once()
            command.assert_called_once()

    def test_one_stream_per_dashboard_cancel_and_reuse(self):
        token = self.post("start")["token"]
        self.post("start", status=409)
        self.post("cancel", "0" * 32, status=409)
        self.assertEqual(self.voice.token, token)
        self.assertEqual(self.post("cancel", token), {})
        self.assertIsNone(self.voice.timer)
        other = self.post("start")["token"]
        self.assertNotEqual(token, other)
        self.voice._expire(token)
        self.assertEqual(self.voice.token, other)
        self.post("audio", token, b"xx", status=409)
        self.load.assert_called_once()

    def test_timeout_and_decode_failure_release_the_stream(self):
        token = self.post("start")["token"]
        self.voice.last_seen -= dictation.IDLE_SECONDS + 1
        self.voice._expire(token)
        self.post("audio", token, b"xx", status=409)
        token = self.post("start")["token"]
        self.model.get_result.side_effect = RuntimeError("private transcript")
        failure = self.post("audio", token, b"xx", status=503)
        self.assertNotIn("private", str(failure))
        self.assertIsNone(self.voice.stream)
        self.assertIsNone(self.voice.timer)

    def test_live_assets_and_keyboard_guards(self):
        def read(path):
            with urllib.request.urlopen(self.server.url + path, timeout=5) as response:
                return response.read().decode()

        self.assertIn("/static/dictation.js", read(""))
        source = read("static/dictation.js")
        self.assertIn("/static/dictation-worklet.js", source)
        self.assertNotIn("https://", source)
        self.assertIn("registerProcessor", read("static/dictation-worklet.js"))
        app = read("static/conversation.js")
        keys = app[app.index("function inputKeyDown") : app.index("function ask(text, source)")]
        for check in ("isComposing", "229", "shiftKey", "preventDefault", "repeat", "submitDraft"):
            self.assertIn(check, keys)
        self.assertNotIn("Ctrl+Enter to send", app)

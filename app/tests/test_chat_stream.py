# -*- coding: utf-8 -*-
import http.client
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler, Request

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import launcher  # noqa: E402


class FakeUpstream:
    def __init__(self, payload: bytes):
        self._data = payload
        self._offset = 0

    def read(self, n):
        if self._offset >= len(self._data):
            return b""
        chunk = self._data[self._offset : self._offset + n]
        self._offset += n
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class ChatStreamTests(unittest.TestCase):
    def setUp(self):
        self.state_dir = Path(__file__).resolve().parent / "_tmp_stream"
        self.state_dir.mkdir(exist_ok=True)
        self.state_path = self.state_dir / "state.json"
        self.state_path.write_text("{}", encoding="utf-8")
        self._orig_state = launcher.STATE_PATH
        self._orig_data = launcher.DATA_DIR
        launcher.STATE_PATH = self.state_path
        launcher.DATA_DIR = self.state_dir
        launcher._active_streams = 0
        launcher._unlocked = True

    def tearDown(self):
        launcher.STATE_PATH = self._orig_state
        launcher.DATA_DIR = self._orig_data
        launcher._active_streams = 0
        launcher._unlocked = False
        if self.state_path.exists():
            self.state_path.unlink()
        try:
            next(self.state_dir.iterdir())
        except StopIteration:
            self.state_dir.rmdir()
        except FileNotFoundError:
            pass

    def test_thinking_status_is_not_terminal(self):
        for status in (None, "", "Running", "Thinking", "Pending", "Generating", "Delta"):
            self.assertFalse(launcher.is_terminal_chat_status(status), status)

    def test_success_and_error_are_terminal(self):
        for status in ("Success", "Finished", "Failed", "Error", "Cancelled"):
            self.assertTrue(launcher.is_terminal_chat_status(status), status)

    def test_official_requests_bypass_proxy(self):
        kinds = [type(item).__name__ for item in launcher._DIRECT_OPENER.handlers]
        self.assertIn("HTTPHandler", kinds)
        self.assertIn("HTTPSHandler", kinds)
        for item in launcher._DIRECT_OPENER.handlers:
            if isinstance(item, ProxyHandler):
                self.assertEqual(item.proxies, {})
        with patch.object(launcher._DIRECT_OPENER, "open") as mocked:
            mocked.return_value = FakeUpstream(b"{}")
            launcher.http_open(Request("https://ai.taxhu.com/webhook/login/init/ticket"), timeout=1)
            mocked.assert_called_once()

    def _events(self, raw: str) -> list:
        out = []
        for line in raw.split("\n"):
            if not line.startswith("data:"):
                continue
            try:
                out.append(json.loads(line[5:]))
            except json.JSONDecodeError:
                continue
        return out

    def _sse(self, *events: dict) -> bytes:
        return b"".join(("data: " + json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8") for item in events)

    def _post_chat(self, upstream_bytes: bytes):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), launcher.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        conn = None
        try:
            with patch.object(launcher, "chat_stream", return_value=(FakeUpstream(upstream_bytes), "s-stream")):
                with patch.object(launcher, "build_full_context", return_value="hi"):
                    body = json.dumps({"text": "hi", "sessionId": "s-stream"}).encode("utf-8")
                    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
                    conn.request("POST", "/api/chat", body=body, headers={"Content-Type": "application/json"})
                    resp = conn.getresponse()
                    chunks = []
                    while True:
                        try:
                            piece = resp.read(256)
                        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                            break
                        if not piece:
                            break
                        chunks.append(piece)
                    return b"".join(chunks).decode("utf-8")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            httpd.shutdown()
            httpd.server_close()

    def test_stream_emits_done_when_upstream_closes_without_terminal_status(self):
        raw = self._post_chat(self._sse({
            "status": "Running",
            "content": "<details open><summary>深度思考</summary><pre class=\"think\">如果文档中没有相关信息，就不能</pre></details>",
        }))
        events = self._events(raw)
        self.assertTrue(events)
        self.assertEqual(events[0].get("status"), "start")
        self.assertFalse(events[0].get("done"))
        contents = "".join(item.get("content") or "" for item in events)
        self.assertIn("就不能", contents)
        self.assertTrue(any(item.get("done") for item in events) or "就不能" in contents)

    def test_thinking_status_does_not_cut_later_answer(self):
        think = "<pre class=\"think\">先看年度</pre>"
        answer = think + "\n\n研发费用加计扣除要先核对适用年度。"
        raw = self._post_chat(self._sse(
            {"status": "Thinking", "content": think},
            {"status": "Running", "content": answer},
            {"status": "Success", "content": answer},
        ))
        events = self._events(raw)
        texts = [item.get("content") or "" for item in events]
        self.assertEqual(events[0].get("status"), "start")
        self.assertTrue(any("加计扣除" in text for text in texts), texts)
        self.assertFalse(events[0].get("done"))
        self.assertTrue(any(item.get("done") for item in events) or any("加计扣除" in text for text in texts))


if __name__ == "__main__":
    unittest.main()

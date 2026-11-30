# -*- coding: utf-8 -*-
import http.client
import json
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import launcher  # noqa: E402


class SessionSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.id().replace(".", "_"))
        self.state_dir = Path(__file__).resolve().parent / "_tmp_state"
        self.state_dir.mkdir(exist_ok=True)
        self.state_path = self.state_dir / "state.json"
        self.state_path.write_text("{}", encoding="utf-8")
        self._orig_state = launcher.STATE_PATH
        self._orig_data = launcher.DATA_DIR
        launcher.STATE_PATH = self.state_path
        launcher.DATA_DIR = self.state_dir
        launcher._active_streams = 0

    def tearDown(self):
        launcher.STATE_PATH = self._orig_state
        launcher.DATA_DIR = self._orig_data
        launcher._active_streams = 0
        if self.state_path.exists():
            self.state_path.unlink()
        try:
            next(self.state_dir.iterdir())
        except StopIteration:
            self.state_dir.rmdir()
        except FileNotFoundError:
            pass

    def _write_state(self, payload):
        self.state_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_session_messages_prefers_local_and_skips_remote(self):
        self._write_state(
            {
                "sessionId": "s1",
                "conversations": [
                    {
                        "sessionId": "s1",
                        "title": "研发费用",
                        "messages": [
                            {"role": "user", "content": "研发费用怎么加计扣除？", "time": "2026年8月18日 10:00"},
                            {"role": "bot", "content": "先看所属年度。", "time": "2026年8月18日 10:01"},
                        ],
                    }
                ],
            }
        )

        def boom(_session_id):
            raise AssertionError("official_history should not run when local messages exist")

        with patch.object(launcher, "official_history", side_effect=boom):
            messages = launcher.session_messages("s1")
        self.assertEqual(messages[0]["content"], "研发费用怎么加计扣除？")
        self.assertEqual(len(messages), 2)

    def test_session_messages_never_syncs_remote(self):
        self._write_state({"sessionId": "s2", "conversations": [{"sessionId": "s2", "title": "新对话", "messages": []}]})

        def boom(_session_id):
            raise AssertionError("official_history should never run")

        with patch.object(launcher, "official_history", side_effect=boom):
            self.assertEqual(launcher.session_messages("s2"), [])
            self.assertEqual(launcher.session_messages("missing"), [])

    def test_begin_user_turn_is_visible_before_bot_finishes(self):
        self._write_state({"sessionId": "s3", "conversations": []})
        launcher.begin_user_turn("s3", "取暖费个人所得税政策")
        messages = launcher.session_messages("s3")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["role"], "user")
        self.assertEqual(messages[0]["content"], "取暖费个人所得税政策")

    def test_begin_user_turn_does_not_duplicate_same_question(self):
        self._write_state({"sessionId": "s4b", "conversations": []})
        launcher.begin_user_turn("s4b", "企业纳税信用等级什么情况下会被降为D级")
        launcher.begin_user_turn("s4b", "企业纳税信用等级什么情况下会被降为D级")
        messages = launcher.session_messages("s4b")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["role"], "user")

    def test_build_full_context_skips_duplicate_and_placeholder(self):
        self._write_state(
            {
                "sessionId": "s4c",
                "conversations": [
                    {
                        "sessionId": "s4c",
                        "title": "信用",
                        "messages": [
                            {"role": "user", "content": "在吗，你干嘛呢", "time": "t0"},
                            {"role": "bot", "content": "您好。", "time": "t0"},
                            {"role": "user", "content": "企业纳税信用等级", "time": "t1"},
                            {"role": "bot", "content": "正在作答…", "time": "t1"},
                            {"role": "user", "content": "企业纳税信用等级", "time": "t1"},
                        ],
                    }
                ],
            }
        )
        prompt = launcher.build_full_context("s4c", "企业纳税信用等级")
        self.assertEqual(prompt.count("企业纳税信用等级"), 1)
        self.assertNotIn("正在作答", prompt)

    def test_finish_bot_turn_does_not_duplicate_user(self):
        self._write_state({"sessionId": "s4", "conversations": []})
        launcher.begin_user_turn("s4", "私车公用怎么处理？")
        launcher.finish_bot_turn("s4", "按福利或报销口径区分。")
        messages = launcher.session_messages("s4")
        roles = [item["role"] for item in messages]
        self.assertEqual(roles, ["user", "bot"])
        self.assertEqual(messages[0]["content"], "私车公用怎么处理？")
        self.assertNotIn("pending", messages[0])

    def test_export_conversation_writes_requested_formats(self):
        items = [
            {"role": "user", "text": "问一下加计扣除", "time": "2026年8月18日 15:00"},
            {"role": "assistant", "text": "先看所属年度。", "time": "2026年8月18日 15:00"},
        ]
        docx_path = launcher.export_conversation("docx", items, self.state_dir / "out.docx")
        md_path = launcher.export_conversation("md", items, self.state_dir / "out.md")
        self.assertTrue(docx_path.is_file())
        self.assertTrue(md_path.is_file())
        self.assertGreater(docx_path.stat().st_size, 200)
        self.assertIn("问一下加计扣除", md_path.read_text(encoding="utf-8"))

    def test_export_http_saves_without_dialog(self):
        self._write_state({"sessionId": "s6", "conversations": []})
        launcher.begin_user_turn("s6", "私车公用怎么处理？")
        launcher.finish_bot_turn("s6", "按报销口径区分。")
        launcher._unlocked = True
        dest = self.state_dir / "http-out.md"
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), launcher.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        time.sleep(0.05)
        try:
            body = json.dumps({
                "format": "md",
                "choosePath": False,
                "savePath": str(dest),
                "messages": [
                    {"role": "user", "text": "私车公用怎么处理？"},
                    {"role": "assistant", "text": "按报销口径区分。"},
                ],
            }).encode("utf-8")
            payload = None
            last_err = None
            for _ in range(3):
                conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
                try:
                    conn.request("POST", "/api/export", body=body, headers={"Content-Type": "application/json"})
                    resp = conn.getresponse()
                    payload = json.loads(resp.read().decode("utf-8"))
                    last_err = None
                    break
                except (ConnectionResetError, ConnectionAbortedError) as exc:
                    last_err = exc
                    time.sleep(0.05)
                finally:
                    conn.close()
            if last_err:
                raise last_err
            self.assertTrue(payload.get("ok"), payload)
            self.assertTrue(Path(payload["path"]).is_file())
            self.assertIn("私车公用怎么处理？", Path(payload["path"]).read_text(encoding="utf-8"))
        finally:
            httpd.shutdown()
            httpd.server_close()
            launcher._unlocked = False

    def test_open_http_returns_local_user_without_remote(self):
        self._write_state({"sessionId": "s5", "conversations": []})
        launcher.begin_user_turn("s5", "劳务报酬个人所得税如何计算？")
        launcher._unlocked = True
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), launcher.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        time.sleep(0.05)
        try:
            def boom(_session_id):
                raise AssertionError("official_history should not run on /api/open")

            body = json.dumps({"sessionId": "s5"}).encode("utf-8")
            with patch.object(launcher, "official_history", side_effect=boom):
                started = time.perf_counter()
                payload = None
                last_err = None
                for _ in range(3):
                    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=2)
                    try:
                        conn.request("POST", "/api/open", body=body, headers={"Content-Type": "application/json"})
                        resp = conn.getresponse()
                        payload = json.loads(resp.read().decode("utf-8"))
                        last_err = None
                        break
                    except (ConnectionResetError, ConnectionAbortedError) as exc:
                        last_err = exc
                        time.sleep(0.05)
                    finally:
                        conn.close()
                if last_err:
                    raise last_err
                elapsed = time.perf_counter() - started
            self.assertTrue(payload.get("ok"))
            self.assertEqual(payload["messages"][0]["content"], "劳务报酬个人所得税如何计算？")
            self.assertLess(elapsed, 0.3)
        finally:
            httpd.shutdown()
            httpd.server_close()
            launcher._unlocked = False

    def test_concurrent_turns_keep_separate_sessions(self):
        self._write_state({"sessionId": "sa", "conversations": []})
        errors = []

        def one():
            try:
                launcher.begin_user_turn("sa", "问题A")
                launcher.finish_bot_turn("sa", "回答A")
            except Exception as exc:
                errors.append(exc)

        def two():
            try:
                launcher.begin_user_turn("sb", "问题B")
                launcher.finish_bot_turn("sb", "回答B")
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=one)
        t2 = threading.Thread(target=two)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        self.assertEqual(errors, [])
        a = launcher.session_messages("sa")
        b = launcher.session_messages("sb")
        self.assertEqual([item["content"] for item in a], ["问题A", "回答A"])
        self.assertEqual([item["content"] for item in b], ["问题B", "回答B"])


if __name__ == "__main__":
    unittest.main()

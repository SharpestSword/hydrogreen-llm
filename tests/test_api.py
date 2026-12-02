"""HTTP 接口冒烟测试：真实启动本地服务并通过 urllib 调用。"""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from hydrogreen import server


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        server.APP = server.Application()
        server.Handler.log_message = lambda *args, **kwargs: None  # 测试期间静音
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path: str) -> tuple[int, bytes]:
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.read()

    def post(self, path: str, payload: dict) -> tuple[int, dict]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_health(self) -> None:
        status, body = self.get("/api/health")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertIn(data["mode"], ("llm", "offline"))
        self.assertGreaterEqual(data["kb"]["documents"], 6)

    def test_catalog(self) -> None:
        status, body = self.get("/api/catalog")
        self.assertEqual(status, 200)
        data = json.loads(body)["data"]
        self.assertGreaterEqual(len(data["models"]), 10)
        self.assertTrue(any(m["id"] == "llama3.1-70b" for m in data["models"]))

    def test_index_page(self) -> None:
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("水智绿算", body.decode("utf-8"))

    def test_chat(self) -> None:
        status, data = self.post(
            "/api/chat",
            {"message": "70B 训练 15 万亿 token，30 天完成，需要多少 H100？", "session_id": "api"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("tCO₂e", data["answer"])
        self.assertGreaterEqual(len(data["steps"]), 1)

    def test_estimate_endpoint(self) -> None:
        status, data = self.post(
            "/api/estimate",
            {"type": "training", "model": "qwen2.5-32b", "tokens_t": 1, "gpu_count": 64},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["data"]["scenario"], "training")

    def test_bad_request(self) -> None:
        status, data = self.post("/api/chat", {"message": ""})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_not_found(self) -> None:
        status, _ = self.get("/api/nope")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()

"""大模型函数调用循环测试（用本地 Mock 服务模拟 OpenAI 兼容接口）。"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from hydrogreen.agent import Agent
from hydrogreen.llm import LLMClient, LLMConfig, LLMError

CALLS: list[dict] = []


class MockLLMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        CALLS.append(body)
        if len(CALLS) == 1:
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "estimate_training",
                            "arguments": json.dumps(
                                {"model": "qwen2.5-32b", "tokens_t": 1, "gpu_count": 64}
                            ),
                        },
                    }
                ],
            }
        else:
            message = {"role": "assistant", "content": "已完成测算：64 张卡，请查看指标表。"}
        payload = json.dumps({"choices": [{"message": message}]}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args) -> None:  # 静音
        pass


class LLMLoopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockLLMHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def make_agent(self) -> Agent:
        CALLS.clear()
        client = LLMClient(
            LLMConfig(
                base_url=f"http://127.0.0.1:{self.port}/v1",
                api_key="test",
                model="mock-model",
                timeout=5,
            )
        )
        return Agent(llm=client)

    def test_tool_call_loop(self) -> None:
        agent = self.make_agent()
        result = agent.run("32B 训练 1 万亿 token 需要多少卡？", session_id="llm-1")
        self.assertEqual(result.mode, "llm")
        self.assertIn("已完成测算", result.answer)
        names = [s["name"] for s in result.steps]
        self.assertEqual(names, ["mock-model", "estimate_training", "mock-model"])
        self.assertIsNotNone(result.data)
        self.assertEqual(result.data["compute"]["gpu_count"], 64)
        # 第二轮请求应当带上工具结果
        second = CALLS[1]["messages"]
        self.assertEqual(second[-1]["role"], "tool")
        self.assertEqual(second[-1]["tool_call_id"], "call_1")
        self.assertIn("64", second[-1]["content"])

    def test_fallback_when_llm_unreachable(self) -> None:
        client = LLMClient(
            LLMConfig(base_url="http://127.0.0.1:9/v1", api_key="x", model="mock", timeout=1)
        )
        agent = Agent(llm=client)
        result = agent.run("70B 训练 15 万亿 token，30 天完成，需要多少张 H100？", session_id="llm-2")
        self.assertEqual(result.mode, "offline-fallback")
        self.assertIn("大模型接口暂不可用", result.answer)
        self.assertIn("卡时", result.answer)

    def test_config_from_env(self) -> None:
        import os

        old = os.environ.get("LLM_API_KEY")
        os.environ["LLM_API_KEY"] = "sk-test"
        try:
            cfg = LLMConfig.from_env()
            self.assertIsNotNone(cfg)
            self.assertEqual(cfg.api_key, "sk-test")
        finally:
            if old is None:
                os.environ.pop("LLM_API_KEY", None)
            else:
                os.environ["LLM_API_KEY"] = old

    def test_chat_url_normalization(self) -> None:
        cfg = LLMConfig(base_url="https://api.deepseek.com/v1/", api_key="x", model="m")
        self.assertEqual(cfg.chat_url, "https://api.deepseek.com/v1/chat/completions")
        cfg2 = LLMConfig(base_url="https://x.y/v1/chat/completions", api_key="x", model="m")
        self.assertEqual(cfg2.chat_url, "https://x.y/v1/chat/completions")


if __name__ == "__main__":
    unittest.main()

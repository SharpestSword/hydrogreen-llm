"""大模型推理层（OpenAI 兼容协议）。

支持 DeepSeek、通义千问（DashScope 兼容模式）、Kimi、智谱、OpenAI 以及本地
Ollama / vLLM / Xinference 等任何提供 ``/chat/completions`` 的服务。
未配置密钥时由 Agent 自动切换到内置的确定性规划器（离线模式），
保证在无网络、无密钥的答辩环境中也能完整演示。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_ENV_KEYS = ("LLM_API_KEY", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY", "OPENAI_API_KEY", "MOONSHOT_API_KEY")
_ENV_BASE = ("LLM_BASE_URL", "OPENAI_BASE_URL", "DEEPSEEK_BASE_URL")


class LLMError(RuntimeError):
    """大模型调用失败（网络、鉴权、返回格式等）。"""


def load_dotenv(path: str | Path | None = None) -> None:
    """极简 .env 读取，仅补充尚未设置的环境变量。"""
    path = Path(path or Path(__file__).resolve().parent.parent / ".env")
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass
class LLMConfig:
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    timeout: float = 60.0
    temperature: float = 0.2
    max_tokens: int = 1600
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def chat_url(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    @classmethod
    def from_env(cls) -> "LLMConfig | None":
        load_dotenv()
        key = next((os.environ[k] for k in _ENV_KEYS if os.environ.get(k)), "")
        if not key:
            return None
        base = next((os.environ[k] for k in _ENV_BASE if os.environ.get(k)), "https://api.deepseek.com/v1")
        return cls(
            base_url=base,
            api_key=key,
            model=os.environ.get("LLM_MODEL", "deepseek-chat"),
            temperature=float(os.environ.get("LLM_TEMPERATURE", "0.2")),
            max_tokens=int(os.environ.get("LLM_MAX_TOKENS", "1600")),
            timeout=float(os.environ.get("LLM_TIMEOUT", "60")),
        )


class LLMClient:
    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    @property
    def name(self) -> str:
        return f"{self.config.model}"

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """调用一次对话补全，返回 assistant message（含 tool_calls）。"""
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.config.chat_url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8")[:500]
            except Exception:  # noqa: BLE001
                pass
            raise LLMError(f"大模型接口返回 HTTP {exc.code}：{detail}") from exc
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"大模型接口连接失败：{exc}") from exc

        try:
            obj = json.loads(body)
            message = obj["choices"][0]["message"]
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"大模型返回格式异常：{body[:300]}") from exc

        # 兼容旧式 function_call 字段
        if message.get("function_call") and not message.get("tool_calls"):
            fc = message["function_call"]
            message["tool_calls"] = [
                {
                    "id": "call_legacy",
                    "type": "function",
                    "function": {"name": fc.get("name"), "arguments": fc.get("arguments") or "{}"},
                }
            ]
        return message

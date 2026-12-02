"""HTTP 服务：零依赖（仅标准库）的 API + 静态前端。

启动：
    python run.py --port 8000

接口：
    GET  /api/health     健康检查与运行模式
    GET  /api/catalog    模型/卡/地区/水电站/制冷目录
    GET  /api/knowledge  知识库目录
    POST /api/chat       {"message": "...", "history": [...], "session_id": "..."}
    POST /api/estimate   {"type": "training"|"inference", ...}
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import socket
import sys
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from . import __version__, catalog, engine
from .agent import Agent
from .kb import KnowledgeBase
from .tools import ToolBox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
MAX_BODY = 256 * 1024


class Application:
    """封装业务对象，供各请求线程共享。"""

    def __init__(self) -> None:
        self.kb = KnowledgeBase()
        self.tools = ToolBox(self.kb)
        self.agent = Agent(kb=self.kb, toolbox=self.tools)
        self.started = time.time()

    @property
    def mode(self) -> str:
        return "llm" if self.agent.client is not None else "offline"

    def summary(self) -> dict[str, Any]:
        return {
            "ok": True,
            "version": __version__,
            "mode": self.mode,
            "model": self.agent.client.name if self.agent.client else "内置规划器",
            "kb": self.kb.stats(),
            "catalog": {
                "models": len(catalog.all_models()),
                "gpus": len(catalog.all_gpus()),
                "regions": len(catalog.all_regions()),
                "stations": len(catalog.all_stations()),
            },
            "uptime_s": round(time.time() - self.started, 1),
        }


APP: Application | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = f"HydroGreen/{__version__}"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------------ 路由
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path == "/api/health":
                self._json(HTTPStatus.OK, APP.summary())
            elif path == "/api/catalog":
                self._json(HTTPStatus.OK, {"ok": True, "data": catalog.catalog_snapshot()})
            elif path == "/api/knowledge":
                self._json(
                    HTTPStatus.OK,
                    {"ok": True, "stats": APP.kb.stats(), "documents": APP.kb.outline()},
                )
            elif path in ("/", "/index.html"):
                self._file(WEB_DIR / "index.html")
            elif path.startswith("/static/"):
                self._file(WEB_DIR / unquote(path[len("/static/") :]))
            elif path == "/favicon.ico":
                self._json(HTTPStatus.OK, {"ok": True})
            else:
                self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "接口不存在"})
        except BrokenPipeError:
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "服务内部错误"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except ValueError as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return
        try:
            if path == "/api/chat":
                self._chat(body)
            elif path == "/api/estimate":
                self._estimate(body)
            else:
                self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "接口不存在"})
        except BrokenPipeError:
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "测算失败，请检查输入参数"})

    # ------------------------------------------------------------------ 业务
    def _chat(self, body: dict[str, Any]) -> None:
        message = str(body.get("message") or "").strip()
        if not message:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "message 不能为空"})
            return
        if len(message) > 2000:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "问题过长，请控制在 2000 字以内"})
            return
        history = body.get("history") or []
        if not isinstance(history, list):
            history = []
        session_id = str(body.get("session_id") or "anonymous")[:64]
        result = APP.agent.run(message, history=history, session_id=session_id)
        self._json(HTTPStatus.OK, {"ok": True, **result.to_dict()})

    def _estimate(self, body: dict[str, Any]) -> None:
        kind = str(body.get("type") or "training")
        if kind == "training":
            est = engine.estimate_training(
                model=body.get("model"),
                tokens_t=body.get("tokens_t"),
                gpu=body.get("gpu") or "h100-80g",
                duration_days=body.get("duration_days"),
                gpu_count=body.get("gpu_count"),
                mfu=float(body.get("mfu") or 0.40),
                pue=float(body["pue"]) if body.get("pue") is not None else 1.25,
                cooling=body.get("cooling"),
                region=body.get("region") or "全国",
                green_share=float(body.get("green_share") or 0.0),
                mode=body.get("mode") or "pretrain",
            )
        elif kind == "inference":
            est = engine.estimate_inference(
                model=body.get("model"),
                tokens_per_day=float(body.get("tokens_per_day") or 0),
                gpu=body.get("gpu") or "h100-80g",
                region=body.get("region") or "全国",
                pue=float(body["pue"]) if body.get("pue") is not None else 1.25,
                green_share=float(body.get("green_share") or 0.0),
            )
        else:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "type 仅支持 training / inference"})
            return
        self._json(HTTPStatus.OK, {"ok": True, "data": est.to_dict()})

    # ------------------------------------------------------------------ 工具
    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"请求体不是合法 JSON：{exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "文件不存在"})
            return
        if not str(resolved).startswith(str(WEB_DIR.resolve())) or not resolved.is_file():
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "文件不存在"})
            return
        ctype = mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = resolved.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt: str, *args: Any) -> None:  # 只记录错误
        if args and str(args[1]).startswith("4"):
            sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))


def _pick_port(host: str, port: int) -> int:
    """端口被占用时自动顺延，最多尝试 20 个端口。"""
    for candidate in range(port, port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    raise OSError(f"{port}~{port + 19} 端口均被占用")


def main(argv: list[str] | None = None) -> int:
    global APP
    parser = argparse.ArgumentParser(description="HydroGreen-LLM 水利工程大模型算力与碳中和评估助手")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，部署到公网用 0.0.0.0")
    parser.add_argument("--port", type=int, default=8000, help="监听端口")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = parser.parse_args(argv)

    APP = Application()
    port = _pick_port(args.host, args.port)
    server = ThreadingHTTPServer((args.host, port), Handler)
    server.daemon_threads = True

    b = APP.kb.stats()
    print("=" * 64)
    print("  水智绿算 · HydroGreen-LLM")
    print("  水利工程大模型算力需求与碳中和评估助手")
    print("=" * 64)
    print(f"  运行模式 : {'大模型 + 工具调用' if APP.mode == 'llm' else '内置规划器（离线可用）'}")
    if APP.mode == "llm":
        print(f"  模型     : {APP.agent.client.name}")
    print(f"  知识库   : {b['documents']} 篇文档 / {b['chunks']} 个片段")
    print(f"  模型库   : {len(catalog.all_models())} 个模型 / {len(catalog.all_gpus())} 种加速卡")
    print(f"  访问地址 : http://{args.host}:{port}")
    print("=" * 64)
    print("  按 Ctrl+C 停止服务")
    sys.stdout.flush()

    if args.open:
        webbrowser.open(f"http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

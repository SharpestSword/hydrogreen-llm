#!/usr/bin/env python3
"""水智绿算 · HydroGreen-LLM 启动入口。

用法：
    python run.py                 # 默认 127.0.0.1:8000
    python run.py --port 8080     # 指定端口
    python run.py --host 0.0.0.0  # 供局域网/容器访问
    python run.py --open          # 自动打开浏览器
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hydrogreen.server import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

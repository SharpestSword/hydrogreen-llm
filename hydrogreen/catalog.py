"""领域数据目录：模型、加速卡、省级电网、水电站、制冷方案与折算系数。

所有数据存放在项目 ``data/`` 目录下的 JSON 文件中，可通过环境变量
``HYDROGREEN_DATA_DIR`` 指向自定义数据目录，便于替换为最新官方数据。
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(
    os.environ.get("HYDROGREEN_DATA_DIR", PROJECT_ROOT / "data")
).expanduser().resolve()

_NORMALIZE_RE = re.compile(r"[\s_\-·/]+")


def _norm(text: str) -> str:
    """归一化用于模糊匹配：去空格、连字符，转小写。"""
    return _NORMALIZE_RE.sub("", str(text).strip().lower())


@lru_cache(maxsize=None)
def _load(name: str) -> dict[str, Any]:
    path = DATA_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"数据文件缺失：{path}")
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=None)
def models() -> dict[str, dict[str, Any]]:
    return {m["id"]: m for m in _load("models.json")["models"]}


@lru_cache(maxsize=None)
def gpus() -> dict[str, dict[str, Any]]:
    return {g["id"]: g for g in _load("gpus.json")["gpus"]}


@lru_cache(maxsize=None)
def regions() -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in _load("regions.json")["regions"]}


@lru_cache(maxsize=None)
def stations() -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in _load("hydro_stations.json")["stations"]}


@lru_cache(maxsize=None)
def cooling() -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in _load("factors.json")["cooling"]}


@lru_cache(maxsize=None)
def factors() -> dict[str, Any]:
    return dict(_load("factors.json")["factors"])


def meta(name: str) -> dict[str, Any]:
    """返回某个数据文件的 meta 信息（更新时间、来源说明）。"""
    return _load(name).get("meta", {})


def _candidates(item: dict[str, Any]) -> list[str]:
    keys = [item.get("id", ""), item.get("name", "")]
    keys.extend(item.get("aliases") or [])
    return [k for k in keys if k]


def _match(pool: dict[str, dict[str, Any]], query: Any, label: str) -> dict[str, Any]:
    """在数据表中按 id / 名称 / 别名做精确→包含的模糊匹配。"""
    if isinstance(query, dict):
        if query.get("id") in pool:
            return pool[query["id"]]
        query = query.get("name") or query.get("id") or ""
    text = str(query or "").strip()
    if not text:
        raise LookupError(f"未提供{label}")

    q = _norm(text)
    for item in pool.values():
        if _norm(item["id"]) == q:
            return item
    for item in pool.values():
        if _norm(item.get("name", "")) == q:
            return item
    for item in pool.values():
        if any(_norm(a) == q for a in item.get("aliases", [])):
            return item

    # 包含匹配：取匹配键最长者，避免 "7b" 命中 "70b"
    best: tuple[int, dict[str, Any]] | None = None
    for item in pool.values():
        for key in _candidates(item):
            nk = _norm(key)
            if nk and (nk in q or q in nk):
                if best is None or len(nk) > best[0]:
                    best = (len(nk), item)
                break
    if best is not None:
        return best[1]

    # 参数量匹配："70B" / "7b"
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*b", q)
    if m and any("params_total_b" in item for item in pool.values()):
        target = float(m.group(1))
        scored = sorted(
            pool.values(), key=lambda it: abs(float(it["params_total_b"]) - target)
        )
        if scored and abs(float(scored[0]["params_total_b"]) - target) <= max(1.0, target * 0.08):
            return scored[0]

    options = "、".join(list(pool)[:8])
    raise LookupError(f"未找到{label}“{text}”，可选：{options} 等")


def resolve_model(query: Any) -> dict[str, Any]:
    return _match(models(), query, "模型")


def resolve_gpu(query: Any) -> dict[str, Any]:
    return _match(gpus(), query, "加速卡")


def resolve_region(query: Any) -> dict[str, Any]:
    return _match(regions(), query or "全国", "地区")


def resolve_station(query: Any) -> dict[str, Any]:
    return _match(stations(), query, "水电站")


def resolve_cooling(query: Any) -> dict[str, Any]:
    return _match(cooling(), query or "liquid", "制冷方案")


def all_models() -> list[dict[str, Any]]:
    return list(models().values())


def all_gpus() -> list[dict[str, Any]]:
    return list(gpus().values())


def all_regions() -> list[dict[str, Any]]:
    return list(regions().values())


def all_stations() -> list[dict[str, Any]]:
    return list(stations().values())


def all_cooling() -> list[dict[str, Any]]:
    return list(cooling().values())


def catalog_snapshot() -> dict[str, Any]:
    """前端初始化用的轻量目录。"""
    return {
        "models": all_models(),
        "gpus": all_gpus(),
        "regions": all_regions(),
        "stations": all_stations(),
        "cooling": all_cooling(),
        "factors": factors(),
        "meta": {
            "models": meta("models.json"),
            "gpus": meta("gpus.json"),
            "regions": meta("regions.json"),
            "stations": meta("hydro_stations.json"),
            "factors": meta("factors.json"),
        },
    }

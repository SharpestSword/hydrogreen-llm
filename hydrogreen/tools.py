"""工具层：把计算内核与知识库包装成大模型可调用的函数。

每个工具返回``{"ok": bool, "summary": Markdown, "data": {...}}``。
``summary`` 用于离线模式直接展示，``data`` 供大模型二次组织语言与前端渲染。
"""

from __future__ import annotations

from typing import Any, Callable

from . import catalog, engine, greenscale
from .kb import KnowledgeBase

_SUPERSCRIPT = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def sci(value: float, digits: int = 2) -> str:
    if not value:
        return "0"
    exp = int(f"{value:e}".split("e")[1])
    mant = value / (10**exp)
    return f"{mant:.{digits}f}×10{str(exp).translate(_SUPERSCRIPT)}"


def num(value: float, digits: int = 0) -> str:
    return f"{float(value):,.{digits}f}"


def energy(kwh: float) -> str:
    kwh = float(kwh or 0)
    if kwh >= 1e8:
        return f"{kwh / 1e8:,.2f} 亿 kWh"
    if kwh >= 1e4:
        return f"{kwh / 1e4:,.1f} 万 kWh"
    return f"{kwh:,.0f} kWh"


def money(cny: float) -> str:
    cny = float(cny or 0)
    if cny >= 1e8:
        return f"{cny / 1e8:,.2f} 亿元"
    if cny >= 1e4:
        return f"{cny / 1e4:,.1f} 万元"
    return f"{cny:,.0f} 元"


def _warn_block(warnings: list[str]) -> str:
    if not warnings:
        return ""
    lines = "\n".join(f"> ⚠️ {w}" for w in warnings)
    return f"\n\n{lines}"


def format_training(est: engine.Estimate) -> str:
    p, c, e, g = est.params, est.compute, est.energy, est.carbon
    scope = f"{est.gpu['name']}" + (f" × {num(c['gpu_count'])} 卡" if c.get("gpu_count") else "")
    card = [
        ("模型", f"{est.model['name']}（总参 {p['params_total_b']:g}B / 激活 {p['params_active_b']:g}B）"),
        ("训练 token", f"{p['tokens_t']:g} 万亿（{c['tokens_per_param']:g} token/参数）"),
        ("计算量", f"{sci(c['flops'])} FLOPs"),
        ("有效算力", f"{num(c['effective_tflops'])} TFLOPS/卡（MFU {p['mfu']:.0%}）"),
        ("GPU 卡时", f"{num(c['gpu_hours'])} 卡时"),
        ("集群规模", f"{num(c['gpu_count'])} 卡 × {c['duration_days']:g} 天"),
        ("IT 功率", f"{num(est.power['it_power_kw'], 1)} kW"),
        ("IT 电量", energy(e["it_kwh"])),
        ("设施总用电", f"**{energy(e['facility_kwh'])}**（PUE {p['pue']:.2f}）"),
        ("碳排放", f"**{num(g['emissions_t'], 1)} tCO₂e**（{g['effective_factor']:.4f} kgCO₂/kWh，{est.region['name']}）"),
        ("绿电占比", f"{p['green_share']:.0%}（已减 {num(g['saved_t'], 1)} tCO₂e）" if p["green_share"] else "0%（未使用绿电）"),
        ("电费", money(est.cost["electricity_cny"])),
        ("卡时租赁", money(est.cost["gpu_rental_cny"])),
    ]
    if e.get("water_l"):
        card.append(("制冷耗水", f"{num(float(e['water_l']) / 1000, 0)} m³"))
    rows = "\n".join(f"| {k} | {v} |" for k, v in card)
    head = (
        f"### 训练算力与碳排测算｜{est.model['name']}\n\n"
        f"| 指标 | 结果 |\n| --- | --- |\n{rows}"
    )
    return head + _warn_block(est.warnings)


def format_inference(est: engine.Estimate) -> str:
    p, c, e, g = est.params, est.compute, est.energy, est.carbon
    rows = [
        ("模型", f"{est.model['name']}（{est.gpu['name']} × {num(c['gpu_count'])} 卡）"),
        ("日均 token", f"{num(p['tokens_per_day'] / 1e6, 2)} M（{p['days']} 天合计 {num(c['tokens_total'] / 1e9, 1)} B）"),
        ("集群吞吐", f"{num(p['cluster_tps'])} token/s"),
        ("单 token 能耗", f"{c['wh_per_1k_tokens']:g} Wh / 1k tokens"),
        ("日耗电", energy(e["daily_kwh"])),
        ("年耗电", f"**{energy(e['facility_kwh'])}**"),
        ("碳排放", f"**{num(g['emissions_t'], 1)} tCO₂e**（{g['effective_factor']:.4f} kgCO₂/kWh）"),
        ("电费", money(est.cost["electricity_cny"])),
    ]
    if e.get("water_l"):
        rows.append(("制冷耗水", f"{num(float(e['water_l']) / 1000, 0)} m³"))
    body = "\n".join(f"| {k} | {v} |" for k, v in rows)
    return (
        f"### 推理能耗与碳排测算｜{est.model['name']}\n\n"
        f"| 指标 | 结果 |\n| --- | --- |\n{body}" + _warn_block(est.warnings)
    )


def format_compare(estimates: list[engine.Estimate]) -> str:
    header = (
        "| 模型 | 激活参数 | 卡时 | 卡数（30 天） | 总用电 | 碳排放 | 相对 70B |\n"
        "| --- | --- | --- | --- | --- | --- | --- |"
    )
    base = next((e for e in estimates if "70" in e.model["name"]), estimates[-1])
    rows = []
    for est in estimates:
        ratio = est.emissions_t / base.emissions_t if base.emissions_t else 0
        rows.append(
            f"| {est.model['name']} | {est.params['params_active_b']:g}B | {num(est.compute['gpu_hours'])} | "
            f"{num(est.compute['gpu_count'])} | {energy(est.energy['facility_kwh'])} | "
            f"{num(est.emissions_t, 1)} t | {ratio:.0%} |"
        )
    return "### 模型选型对比（同口径：预训练 / H100 / PUE 1.25）\n\n" + header + "\n" + "\n".join(rows)


def format_offset(plan: dict[str, Any]) -> str:
    p = plan["primary"]
    rows = [
        ("需要中和的排放", f"{num(plan['emissions_t'], 1)} tCO₂e"),
        ("电网因子", f"{plan['grid_factor']:.4f} kgCO₂/kWh（{plan['region']['name']}）"),
        ("绿电生命周期因子", f"{plan['green_factor']:.3f} kgCO₂/kWh"),
        ("所需绿电电量", f"**{energy(plan['required_kwh'])}**"),
        ("其中水电自身排放补偿", f"{energy(plan['lifecycle_extra_kwh'])}"),
        ("折算火电节约标煤", f"{num(plan['alternatives']['standard_coal_t'], 1)} t"),
        ("等效植树", f"{num(plan['alternatives']['trees'])} 棵·年"),
        ("碳市场等价成本", money(plan["alternatives"]["carbon_market_cny"])),
    ]
    body = "\n".join(f"| {k} | {v} |" for k, v in rows)
    station_rows = []
    for opt in plan["options"]:
        station_rows.append(
            f"| {opt['name']} | {opt['province']} | {num(opt['capacity_mw'])} | {opt['head_m']:g} | "
            f"{opt['full_load_hours']:.2f} h | {num(opt['water_wan_m3'], 1)} 万 m³ | {opt['annual_share']:.4%} |"
        )
    alt = plan["alternatives"]
    return (
        f"### 水电中和方案\n\n| 指标 | 结果 |\n| --- | --- |\n{body}\n\n"
        f"**推荐电站：{p['name']}**（{p['river']}，装机 {num(p['capacity_mw'])} MW，水头 {p['head_m']:g} m）："
        f"等效满发 **{p['full_load_hours']:.2f} 小时**，需过流 **{num(p['water_wan_m3'], 1)} 万 m³**，"
        f"约占其年发电量的 {p['annual_share']:.4%}。\n\n"
        "| 电站 | 省份 | 装机(MW) | 水头(m) | 满发小时 | 耗水量 | 占年发电量 |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        + "\n".join(station_rows)
        + f"\n\n其他选项：自建光伏约 **{alt['pv_mw']:.1f} MW**，或风电约 **{alt['wind_mw']:.1f} MW**"
        f"（按年利用小时数折算，仅作量级参考）。"
    )


def format_knowledge(hits: list[dict[str, Any]]) -> str:
    if not hits:
        return "知识库中未检索到相关内容，建议换个说法或补充关键词。"
    blocks = []
    for i, h in enumerate(hits, 1):
        text = h["text"].strip()
        if len(text) > 600:
            text = text[:600] + "……"
        blocks.append(f"**[{i}]《{h['title']}》· {h['heading']}**\n\n{text}")
    return "### 知识库检索结果\n\n" + "\n\n---\n\n".join(blocks)


class ToolBox:
    """工具注册表与执行器。"""

    def __init__(self, kb: KnowledgeBase | None = None) -> None:
        self.kb = kb or KnowledgeBase()
        self.registry: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "estimate_training": self._estimate_training,
            "estimate_inference": self._estimate_inference,
            "compare_models": self._compare_models,
            "plan_green_offset": self._plan_offset,
            "search_knowledge": self._search_knowledge,
        }

    # ------------------------------------------------------------------ 描述
    @property
    def schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "estimate_training",
                    "description": "测算大模型训练/微调所需的 GPU 数量、GPU 卡时、耗电量、碳排放与费用。用户询问“需要多少卡”“训练多少天”“训练耗电/碳排”时调用。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "model": {"type": "string", "description": "模型名称或参数量，如 qwen2.5-32b、70B"},
                            "tokens_t": {"type": "number", "description": "训练 token 数，单位万亿；缺省用该模型默认语料规模"},
                            "gpu": {"type": "string", "description": "加速卡型号，如 h100-80g、a100-80g、ascend-910b"},
                            "duration_days": {"type": "number", "description": "计划训练天数；与 gpu_count 二选一"},
                            "gpu_count": {"type": "integer", "description": "GPU 数量；给定时反推工期"},
                            "mfu": {"type": "number", "description": "模型算力利用率，默认 0.40"},
                            "pue": {"type": "number", "description": "数据中心 PUE，默认 1.25"},
                            "cooling": {"type": "string", "description": "制冷方案：liquid / air-advanced / air-typical / legacy"},
                            "region": {"type": "string", "description": "部署省份，决定电网排放因子与电价"},
                            "green_share": {"type": "number", "description": "绿电占比 0~1"},
                            "mode": {"type": "string", "enum": ["pretrain", "finetune", "lora"], "description": "训练方式"},
                        },
                        "required": ["model"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "estimate_inference",
                    "description": "测算大模型推理服务的耗电与碳排放。用户给出日均 token 量、并发或推理服务规模时调用。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "model": {"type": "string", "description": "模型名称"},
                            "tokens_per_day": {"type": "number", "description": "日均 token 处理量"},
                            "gpu": {"type": "string", "description": "推理卡型号"},
                            "region": {"type": "string", "description": "部署省份"},
                            "pue": {"type": "number", "description": "PUE"},
                            "green_share": {"type": "number", "description": "绿电占比 0~1"},
                            "days": {"type": "integer", "description": "统计周期（天），默认 365"},
                        },
                        "required": ["model", "tokens_per_day"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "compare_models",
                    "description": "对多个模型做同口径训练测算并对比（卡数、卡时、耗电、碳排），用于选型建议。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "models": {"type": "array", "items": {"type": "string"}, "description": "待对比模型列表"},
                            "tokens_t": {"type": "number", "description": "统一训练 token 数（万亿）"},
                            "gpu": {"type": "string", "description": "加速卡型号"},
                            "duration_days": {"type": "number", "description": "训练天数"},
                            "region": {"type": "string", "description": "部署省份"},
                            "mode": {"type": "string", "enum": ["pretrain", "finetune", "lora"]},
                        },
                        "required": ["models"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "plan_green_offset",
                    "description": "把碳排放折算为需要多少绿电/水电来中和，给出具体水电站的满发小时、耗水量，以及光伏/风电/植树/碳市场等价方案。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "emissions_t": {"type": "number", "description": "待中和的碳排放，单位 tCO2e"},
                            "region": {"type": "string", "description": "电网所在省份"},
                            "station": {"type": "string", "description": "指定水电站，如 白鹤滩、三峡"},
                            "include_lifecycle": {"type": "boolean", "description": "是否计入水电自身生命周期排放，默认 true"},
                        },
                        "required": ["emissions_t"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_knowledge",
                    "description": "检索绿色算力、大模型能耗、水电碳减排、水利 AI 场景等专业知识库，返回带出处的原文片段。回答概念、方法、政策类问题时先检索。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "检索问题或关键词"},
                            "top_k": {"type": "integer", "description": "返回片段数，默认 4"},
                        },
                        "required": ["query"],
                    },
                },
            },
        ]

    # ------------------------------------------------------------------ 执行
    def dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        fn = self.registry.get(name)
        if fn is None:
            return {"ok": False, "error": f"未知工具：{name}"}
        try:
            return fn(args or {})
        except Exception as exc:  # noqa: BLE001 - 工具错误需要回传给模型
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------------ 实现
    def _estimate_training(self, args: dict[str, Any]) -> dict[str, Any]:
        est = engine.estimate_training(
            model=args.get("model"),
            tokens_t=args.get("tokens_t"),
            gpu=args.get("gpu") or "h100-80g",
            duration_days=args.get("duration_days"),
            gpu_count=args.get("gpu_count"),
            mfu=float(args.get("mfu") or 0.40),
            pue=float(args["pue"]) if args.get("pue") is not None else None,
            cooling=args.get("cooling"),
            region=args.get("region") or "全国",
            green_share=float(args.get("green_share") or 0.0),
            mode=(args.get("mode") or "pretrain"),
        )
        return {"ok": True, "summary": format_training(est), "data": est.to_dict()}

    def _estimate_inference(self, args: dict[str, Any]) -> dict[str, Any]:
        est = engine.estimate_inference(
            model=args.get("model"),
            tokens_per_day=float(args.get("tokens_per_day") or 0),
            gpu=args.get("gpu") or "h100-80g",
            pue=float(args["pue"]) if args.get("pue") is not None else 1.25,
            cooling=args.get("cooling"),
            region=args.get("region") or "全国",
            green_share=float(args.get("green_share") or 0.0),
            days=int(args.get("days") or 365),
        )
        return {"ok": True, "summary": format_inference(est), "data": est.to_dict()}

    def _compare_models(self, args: dict[str, Any]) -> dict[str, Any]:
        models = args.get("models") or []
        if isinstance(models, str):
            models = [m.strip() for m in models.replace("，", ",").split(",") if m.strip()]
        if not models:
            models = ["qwen2.5-7b", "qwen2.5-32b", "qwen2.5-72b"]
        estimates = engine.compare_models(
            model_ids=models,
            tokens_t=args.get("tokens_t"),
            gpu=args.get("gpu") or "h100-80g",
            duration_days=args.get("duration_days"),
            region=args.get("region") or "全国",
            mode=(args.get("mode") or "pretrain"),
        )
        return {
            "ok": True,
            "summary": format_compare(estimates),
            "data": {"items": [e.to_dict() for e in estimates]},
        }

    def _plan_offset(self, args: dict[str, Any]) -> dict[str, Any]:
        plan = greenscale.plan_offset(
            float(args.get("emissions_t") or 0),
            region=args.get("region") or "全国",
            station=args.get("station"),
            include_lifecycle=bool(args.get("include_lifecycle", True)),
        )
        return {"ok": True, "summary": format_offset(plan), "data": plan}

    def _search_knowledge(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()
        top_k = int(args.get("top_k") or 4)
        hits = self.kb.search(query, top_k=top_k)
        return {
            "ok": True,
            "summary": format_knowledge(hits),
            "data": {"query": query, "hits": hits},
        }

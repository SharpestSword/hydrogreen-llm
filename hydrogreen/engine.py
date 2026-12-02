"""算力—能耗—碳排计算内核。

计算链条（与 AGENTS 知识库中的方法一致）：

    训练 FLOPs = 6 × 激活参数量 × 训练 token 数
    GPU 小时   = FLOPs ÷ (单卡峰值算力 × MFU × 3600)
    IT 电量    = GPU 数 × 单卡功率 × (1 + 节点配套开销) × 运行小时
    设施电量   = IT 电量 × PUE
    碳排放     = 设施电量 × (1 − 绿电占比) × 电网因子

推理场景按"吞吐 → 单 token 能耗 → 日/年电量"的顺序折算。
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from . import catalog

# 每参数显存字节数（训练态，ZeRO-3 分片）
_BYTES_PER_PARAM = {
    "pretrain": 16.0,  # BF16 权重2 + 梯度2 + FP32主权重4 + Adam m4 + v4
    "finetune": 16.0,
    "lora": 3.0,  # BF16 冻结基座 + 低秩适配器与优化器状态
}

_IDLE_POWER_FRACTION = 0.35  # 推理服务空载功率占满载比例


def _r(value: float, digits: int = 2) -> float:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 0.0
    return round(float(value), digits)


@dataclass
class Estimate:
    """统一测算结果。前端与工具层都消费该结构。"""

    scenario: str
    model: dict[str, Any]
    gpu: dict[str, Any]
    region: dict[str, Any]
    params: dict[str, Any]
    compute: dict[str, Any]
    power: dict[str, Any]
    energy: dict[str, Any]
    carbon: dict[str, Any]
    cost: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    # —— 便于上层快速取用的派生指标 ——
    @property
    def gpu_count(self) -> int:
        return int(self.compute.get("gpu_count") or 0)

    @property
    def duration_days(self) -> float:
        return float(self.compute.get("duration_days") or 0.0)

    @property
    def facility_kwh(self) -> float:
        return float(self.energy.get("facility_kwh") or 0.0)

    @property
    def emissions_t(self) -> float:
        return float(self.carbon.get("emissions_t") or 0.0)


def _resolve_common(
    *,
    gpu: Any,
    region: Any,
    cooling: Any,
    pue: float | None,
    green_share: float | None,
    electricity_price: float | None,
) -> tuple[dict, dict, float, float, float, list[str]]:
    gpu_item = catalog.resolve_gpu(gpu or "h100-80g")
    region_item = catalog.resolve_region(region or "全国")
    warn: list[str] = []

    if cooling:
        cooling_item = catalog.resolve_cooling(cooling)
        pue_value = float(pue if pue is not None else cooling_item["pue"])
    else:
        pue_value = float(pue if pue is not None else 1.25)

    if pue_value < 1.02:
        warn.append(f"PUE={pue_value:.2f} 低于物理可行值，已按 1.05 计。")
        pue_value = max(pue_value, 1.05)

    share = float(green_share or 0.0)
    if share > 1.0:
        share = share / 100.0  # 兼容 80 表示 80%
    if not 0.0 <= share <= 1.0:
        warn.append("绿电占比应在 0~100% 之间，已截断。")
        share = min(max(share, 0.0), 1.0)

    price = float(electricity_price if electricity_price is not None else region_item["price"])
    return gpu_item, region_item, pue_value, share, price, warn


def estimate_training(
    *,
    model: Any,
    tokens_t: float | None = None,
    gpu: Any = "h100-80g",
    duration_days: float | None = None,
    gpu_count: int | None = None,
    mfu: float = 0.40,
    pue: float | None = None,
    cooling: Any = None,
    region: Any = "全国",
    green_share: float = 0.0,
    node_overhead: float = 0.30,
    power_utilization: float = 0.80,
    mode: str = "pretrain",
    electricity_price: float | None = None,
    carbon_price: float | None = None,
) -> Estimate:
    """训练/微调场景测算。给定 ``duration_days`` 求卡数，或给定 ``gpu_count`` 求工期。"""
    model_item = catalog.resolve_model(model)
    gpu_item, region_item, pue_value, share, price, warnings = _resolve_common(
        gpu=gpu,
        region=region,
        cooling=cooling,
        pue=pue,
        green_share=green_share,
        electricity_price=electricity_price,
    )
    fac = catalog.factors()
    mode = (mode or "pretrain").lower()
    if mode not in _BYTES_PER_PARAM:
        mode = "pretrain"

    params_total = float(model_item["params_total_b"])
    params_active = float(model_item.get("params_active_b") or params_total)
    tokens = float(tokens_t if tokens_t is not None else model_item["default_train_tokens_t"])

    if tokens <= 0:
        raise ValueError("训练 token 数必须大于 0")
    if duration_days is not None and duration_days <= 0:
        raise ValueError("训练天数必须大于 0")
    if gpu_count is not None and gpu_count <= 0:
        raise ValueError("GPU 数量必须大于 0")
    if not 0.05 <= mfu <= 0.9:
        warnings.append(f"MFU={mfu:.2f} 超出常见区间 0.05~0.90，请确认。")

    tokens_count = tokens * 1e12
    flops = 6.0 * params_active * 1e9 * tokens_count
    peak_tflops = float(gpu_item["bf16_tflops_dense"])
    effective_tflops = peak_tflops * mfu
    gpu_hours = flops / (effective_tflops * 1e12 * 3600.0)

    # 工期 ↔ 卡数
    if duration_days and gpu_count:
        planned_hours = gpu_count * duration_days * 24.0
        achieved_days = gpu_hours / gpu_count / 24.0
        warnings.append(
            f"同时给定了 {gpu_count} 卡与 {duration_days} 天，按计算量实际需要 "
            f"{achieved_days:.1f} 天（计划 {planned_hours:.0f} 卡时）。"
        )
        duration = achieved_days
        cards = int(gpu_count)
    elif duration_days:
        duration = float(duration_days)
        cards = max(1, math.ceil(gpu_hours / (duration * 24.0)))
    elif gpu_count:
        cards = int(gpu_count)
        duration = gpu_hours / cards / 24.0
    else:
        duration = 30.0
        cards = max(1, math.ceil(gpu_hours / (duration * 24.0)))
        warnings.append("未指定工期，默认按 30 天倒推所需卡数。")

    hours = duration * 24.0

    # 显存可行性
    bytes_per_param = _BYTES_PER_PARAM[mode]
    need_gb = params_total * 1e9 * bytes_per_param / 1e9
    min_cards_mem = max(1, math.ceil(need_gb / float(gpu_item["hbm_gb"])))
    if cards < min_cards_mem:
        warnings.append(
            f"显存不足：{mode} 训练 {params_total:.0f}B 模型约需 {need_gb:.0f} GB 显存，"
            f"至少 {min_cards_mem} 张 {gpu_item['name']}，当前仅 {cards} 张。"
        )

    tokens_per_param = tokens_count / (params_total * 1e9)
    if tokens_per_param < 20:
        warnings.append(
            f"训练 token / 参数量 ≈ {tokens_per_param:.1f}，低于 Chinchilla 经验值 20，可能欠训练。"
        )
    if params_total >= 200 and mode == "pretrain":
        warnings.append("百 B 级以上模型全量预训练属万卡级项目，建议先评估 LoRA 微调方案。")

    # 功率与电量
    gpu_power_kw = float(gpu_item["power_w"]) * power_utilization / 1000.0
    it_kw = cards * gpu_power_kw * (1.0 + node_overhead)
    facility_kw = it_kw * pue_value
    it_kwh = it_kw * hours
    facility_kwh = facility_kw * hours

    # 碳排
    factor = float(region_item["grid_factor"])
    effective_factor = factor * (1.0 - share)
    emissions_kg = facility_kwh * effective_factor
    baseline_kg = facility_kwh * factor

    # 成本
    elec_cost = facility_kwh * price
    rental_cost = gpu_hours * float(gpu_item["rental_cny_per_hour"])
    carbon_price_value = float(
        carbon_price if carbon_price is not None else fac["carbon_price_cny_per_t"]
    )
    carbon_cost = emissions_kg / 1000.0 * carbon_price_value

    # 水耗：仅在显式指定制冷方案时核算
    water_l = 0.0
    if cooling:
        water_l = facility_kwh * float(catalog.resolve_cooling(cooling)["wue_l_per_kwh"])

    assumptions = [
        f"计算量按 6×N×D 估算，N 取激活参数 {params_active:g}B（{model_item['architecture']}）。",
        f"单卡有效算力 = {peak_tflops:g} TFLOPS × MFU {mfu:.2f} = {effective_tflops:.0f} TFLOPS。",
        f"单卡功率按 TDP {gpu_item['power_w']}W × {power_utilization:.0%} 计，节点配套开销 {node_overhead:.0%}。",
        f"制冷方案 PUE {pue_value:.2f}，电网因子 {factor:.4f} kgCO2/kWh（{region_item['name']}）。",
        "未计入网络传输、存储冷备与故障重跑开销，实际值通常再高 5%~15%。",
    ]

    return Estimate(
        scenario="training",
        model=model_item,
        gpu=gpu_item,
        region=region_item,
        params={
            "params_total_b": params_total,
            "params_active_b": params_active,
            "tokens_t": tokens,
            "tokens_count": tokens_count,
            "training_mode": mode,
            "mfu": round(mfu, 3),
            "green_share": round(share, 4),
            "node_overhead": node_overhead,
            "power_utilization": power_utilization,
            "pue": round(pue_value, 3),
        },
        compute={
            "flops": flops,
            "effective_tflops": _r(effective_tflops, 1),
            "gpu_hours": _r(gpu_hours, 0),
            "gpu_count": cards,
            "duration_days": _r(duration, 2),
            "duration_hours": _r(hours, 1),
            "tokens_per_param": _r(tokens_per_param, 1),
            "min_gpus_memory": min_cards_mem,
            "need_memory_gb": _r(need_gb, 0),
        },
        power={
            "gpu_power_kw": _r(gpu_power_kw, 3),
            "it_power_kw": _r(it_kw, 1),
            "facility_power_kw": _r(facility_kw, 1),
        },
        energy={
            "it_kwh": _r(it_kwh, 0),
            "facility_kwh": _r(facility_kwh, 0),
            "facility_mwh": _r(facility_kwh / 1000.0, 1),
            "per_gpu_kwh": _r(facility_kwh / cards, 0) if cards else 0.0,
            "water_l": _r(water_l, 0),
        },
        carbon={
            "grid_factor": factor,
            "effective_factor": _r(effective_factor, 4),
            "emissions_t": _r(emissions_kg / 1000.0, 2),
            "baseline_emissions_t": _r(baseline_kg / 1000.0, 2),
            "saved_t": _r((baseline_kg - emissions_kg) / 1000.0, 2),
            "intensity_kg_per_kwh": _r(effective_factor, 4),
        },
        cost={
            "electricity_cny": _r(elec_cost, 0),
            "gpu_rental_cny": _r(rental_cost, 0),
            "carbon_cny": _r(carbon_cost, 0),
            "total_cny": _r(elec_cost + rental_cost, 0),
            "electricity_price": price,
            "carbon_price": carbon_price_value,
        },
        warnings=warnings,
        assumptions=assumptions,
    )


def estimate_inference(
    *,
    model: Any,
    tokens_per_day: float,
    gpu: Any = "h100-80g",
    pue: float | None = 1.25,
    cooling: Any = None,
    region: Any = "全国",
    green_share: float = 0.0,
    days: int = 365,
    electricity_price: float | None = None,
    carbon_price: float | None = None,
) -> Estimate:
    """推理场景测算：按日均 token 量推算年耗电与碳排。"""
    model_item = catalog.resolve_model(model)
    gpu_item, region_item, pue_value, share, price, warnings = _resolve_common(
        gpu=gpu,
        region=region,
        cooling=cooling,
        pue=pue,
        green_share=green_share,
        electricity_price=electricity_price,
    )
    fac = catalog.factors()
    if tokens_per_day <= 0:
        raise ValueError("日均 token 数必须大于 0")
    if days <= 0:
        raise ValueError("统计天数必须大于 0")

    # 吞吐：以 H100 为基准，按显存带宽缩放（decode 阶段带宽敏感）
    h100_bw = float(catalog.gpus()["h100-80g"]["hbm_bandwidth_gbps"])
    bw_ratio = float(gpu_item["hbm_bandwidth_gbps"]) / h100_bw
    scale = max(0.25, min(1.6, bw_ratio))
    per_gpu_tps = float(model_item["infer_tok_s_per_gpu_h100"]) * scale
    replicas = max(1, int(model_item.get("infer_min_gpus") or 1))

    # 多卡张量并行的单卡吞吐按 0.85 折算（通信开销）
    cluster_tps = per_gpu_tps * replicas * (0.85 if replicas > 1 else 1.0)
    active_hours = tokens_per_day / cluster_tps / 3600.0
    if active_hours > 24:
        need = math.ceil(active_hours / 24)
        warnings.append(
            f"单副本满负荷仅能处理 {cluster_tps * 86400 / 1e6:.1f} 百万 token/天，"
            f"当前负载需约 {need} 个副本，已按 {need} 副本计算。"
        )
        replicas *= need
        cluster_tps *= need
        active_hours = tokens_per_day / cluster_tps / 3600.0

    gpu_power_kw = float(gpu_item["power_w"]) * 0.75 / 1000.0
    it_kw = replicas * gpu_power_kw * 1.30
    facility_kw = it_kw * pue_value

    # 服务常驻：活跃时长满功率 + 其余时间空载
    idle_hours = max(0.0, 24.0 - active_hours)
    daily_kwh = facility_kw * (active_hours + idle_hours * _IDLE_POWER_FRACTION)
    total_kwh = daily_kwh * days

    factor = float(region_item["grid_factor"])
    effective_factor = factor * (1.0 - share)
    emissions_t = total_kwh * effective_factor / 1000.0
    baseline_t = total_kwh * factor / 1000.0
    wh_per_1k = (facility_kw * 1000.0 / cluster_tps) * (1000.0 / 3600.0)

    elec_cost = total_kwh * price
    rental_cost = replicas * days * 24.0 * float(gpu_item["rental_cny_per_hour"])
    carbon_price_value = float(
        carbon_price if carbon_price is not None else fac["carbon_price_cny_per_t"]
    )

    assumptions = [
        f"单副本吞吐按 {per_gpu_tps:.0f} token/s/卡 × {replicas} 卡估算（{gpu_item['name']}，带宽缩放 {scale:.2f}）。",
        f"服务 7×24 常驻，空载功率按满载的 {_IDLE_POWER_FRACTION:.0%} 计。",
        f"PUE {pue_value:.2f}，电网因子 {factor:.4f} kgCO2/kWh（{region_item['name']}）。",
        "未计入训练、模型热更新与存储开销。",
    ]

    return Estimate(
        scenario="inference",
        model=model_item,
        gpu=gpu_item,
        region=region_item,
        params={
            "tokens_per_day": tokens_per_day,
            "days": days,
            "replicas": replicas,
            "green_share": round(share, 4),
            "pue": round(pue_value, 3),
            "cluster_tps": _r(cluster_tps, 0),
        },
        compute={
            "tokens_total": _r(tokens_per_day * days, 0),
            "active_hours_per_day": _r(active_hours, 2),
            "wh_per_1k_tokens": _r(wh_per_1k, 2),
            "gpu_count": replicas,
            "gpu_hours": _r(replicas * days * 24.0, 0),
            "duration_days": days,
        },
        power={
            "gpu_power_kw": _r(gpu_power_kw, 3),
            "it_power_kw": _r(it_kw, 2),
            "facility_power_kw": _r(facility_kw, 2),
        },
        energy={
            "daily_kwh": _r(daily_kwh, 1),
            "facility_kwh": _r(total_kwh, 0),
            "facility_mwh": _r(total_kwh / 1000.0, 1),
            "water_l": _r(total_kwh * float(catalog.resolve_cooling(cooling)["wue_l_per_kwh"]), 0)
            if cooling
            else 0.0,
        },
        carbon={
            "grid_factor": factor,
            "effective_factor": _r(effective_factor, 4),
            "emissions_t": _r(emissions_t, 2),
            "baseline_emissions_t": _r(baseline_t, 2),
            "saved_t": _r(baseline_t - emissions_t, 2),
            "intensity_kg_per_kwh": _r(effective_factor, 4),
        },
        cost={
            "electricity_cny": _r(elec_cost, 0),
            "gpu_rental_cny": _r(rental_cost, 0),
            "carbon_cny": _r(emissions_t * carbon_price_value, 0),
            "total_cny": _r(elec_cost + rental_cost, 0),
            "electricity_price": price,
            "carbon_price": carbon_price_value,
        },
        warnings=warnings,
        assumptions=assumptions,
    )


def compare_models(
    *,
    model_ids: list[Any],
    tokens_t: float | None = None,
    gpu: Any = "h100-80g",
    duration_days: float | None = None,
    region: Any = "全国",
    mfu: float = 0.40,
    pue: float = 1.25,
    mode: str = "pretrain",
) -> list[Estimate]:
    """对多个模型做同口径测算，用于选型对比。"""
    results: list[Estimate] = []
    for mid in model_ids:
        results.append(
            estimate_training(
                model=mid,
                tokens_t=tokens_t,
                gpu=gpu,
                duration_days=duration_days,
                region=region,
                mfu=mfu,
                pue=pue,
                mode=mode,
            )
        )
    return results

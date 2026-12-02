"""绿电与水电中和折算。

核心关系：

    需要的绿电电量 = 待中和排放量 ÷（电网因子 − 绿电全生命周期因子）

再按水电站的水头与综合效率折算为发电水量：

    V = 3.6e6 ÷ (ρ · g · H · η)   [m³/kWh]
"""

from __future__ import annotations

import math
from typing import Any, Iterable

from . import catalog


def _r(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def water_per_kwh(head_m: float, efficiency: float = 0.88) -> float:
    """发 1 kWh 电所需过流水量（m³）。"""
    fac = catalog.factors()
    if head_m <= 0:
        raise ValueError("水头必须大于 0")
    efficiency = min(max(efficiency, 0.5), 0.98)
    return (3.6e6) / (
        fac["water_density_kg_per_m3"] * fac["gravity"] * head_m * efficiency
    )


def required_green_kwh(
    emissions_t: float,
    grid_factor: float,
    green_factor: float | None = None,
) -> float:
    """中和给定排放量所需的绿电电量（kWh）。"""
    fac = catalog.factors()
    green = (
        float(green_factor)
        if green_factor is not None
        else float(fac["hydro_lifecycle_emission_kg_per_kwh"])
    )
    delta = float(grid_factor) - green
    if delta <= 0:
        raise ValueError("电网因子必须大于绿电生命周期因子")
    return float(emissions_t) * 1000.0 / delta


def station_option(station: dict[str, Any], kwh: float) -> dict[str, Any]:
    """把电量折算到具体水电站：满发小时、耗水量、占年发电量比例。"""
    capacity_mw = float(station["capacity_mw"])
    annual_gwh = float(station["annual_gwh"])
    head = float(station["head_m"])
    eff = float(station.get("efficiency") or 0.88)

    full_load_hours = kwh / (capacity_mw * 1000.0) if capacity_mw else 0.0
    water = kwh * water_per_kwh(head, eff)
    annual_kwh = annual_gwh * 1e5  # 亿 kWh → kWh
    return {
        "id": station["id"],
        "name": station["name"],
        "province": station["province"],
        "river": station.get("river", ""),
        "capacity_mw": capacity_mw,
        "head_m": head,
        "full_load_hours": _r(full_load_hours, 3),
        "full_load_days": _r(full_load_hours / 24.0, 3),
        "water_m3": _r(water, 0),
        "water_wan_m3": _r(water / 1e4, 1),
        "annual_share": _r(kwh / annual_kwh, 6) if annual_kwh else 0.0,
    }


def plan_offset(
    emissions_t: float,
    *,
    region: Any = "全国",
    station: Any = None,
    include_lifecycle: bool = True,
    candidates: int = 4,
) -> dict[str, Any]:
    """生成"需要多少水电来中和"的方案。"""
    if emissions_t < 0:
        raise ValueError("排放量不能为负")
    fac = catalog.factors()
    region_item = catalog.resolve_region(region)
    grid_factor = float(region_item["grid_factor"])
    green_factor = float(fac["hydro_lifecycle_emission_kg_per_kwh"]) if include_lifecycle else 0.0
    kwh = required_green_kwh(emissions_t, grid_factor, green_factor)
    if include_lifecycle:
        kwh_without = required_green_kwh(emissions_t, grid_factor, 0.0)
        lifecycle_extra = kwh - kwh_without
    else:
        kwh_without = kwh
        lifecycle_extra = 0.0

    pool: Iterable[dict[str, Any]] = catalog.all_stations()
    if station:
        picked = [catalog.resolve_station(station)]
    else:
        # 同省电站优先，其次按装机容量排序
        same_province = [s for s in pool if s["province"] == region_item["id"]]
        ordered = same_province + sorted(
            [s for s in pool if s not in same_province],
            key=lambda s: -float(s["capacity_mw"]),
        )
        picked = ordered[: max(1, candidates)]

    options = [station_option(s, kwh) for s in picked]
    primary = options[0]

    pv_mw = kwh / (fac["hours_per_year"] * fac["solar_capacity_factor"])
    wind_mw = kwh / (fac["hours_per_year"] * fac["wind_capacity_factor"])
    trees = float(emissions_t) * 1000.0 / fac["tree_absorption_kg_per_year"]
    coal_t = kwh * fac["standard_coal_g_per_kwh"] / 1e6

    return {
        "ok": True,
        "emissions_t": _r(emissions_t, 2),
        "region": {
            "id": region_item["id"],
            "name": region_item["name"],
            "grid_factor": grid_factor,
        },
        "grid_factor": grid_factor,
        "green_factor": green_factor,
        "include_lifecycle": include_lifecycle,
        "required_kwh": _r(kwh, 0),
        "required_mwh": _r(kwh / 1000.0, 1),
        "required_gwh": _r(kwh / 1e6, 2),
        "lifecycle_extra_kwh": _r(lifecycle_extra, 0),
        "keep_it_simple_kwh": _r(kwh_without, 0),
        "primary": primary,
        "options": options,
        "alternatives": {
            "pv_mw": _r(pv_mw, 1),
            "wind_mw": _r(wind_mw, 1),
            "trees": _r(trees, 0),
            "standard_coal_t": _r(coal_t, 1),
            "carbon_market_cny": _r(emissions_t * fac["carbon_price_cny_per_t"], 0),
        },
        "water_per_kwh": _r(water_per_kwh(primary["head_m"] if station else 100.0, 0.88), 2),
    }


def energy_to_emissions(
    kwh: float, *, region: Any = "全国", green_share: float = 0.0
) -> dict[str, Any]:
    """把电量折算为碳排放（范围二）。"""
    region_item = catalog.resolve_region(region)
    factor = float(region_item["grid_factor"])
    share = green_share / 100.0 if green_share > 1 else green_share
    share = min(max(share, 0.0), 1.0)
    emissions_kg = kwh * factor * (1.0 - share)
    return {
        "kwh": _r(kwh, 1),
        "region": region_item["name"],
        "grid_factor": factor,
        "green_share": share,
        "effective_factor": _r(factor * (1 - share), 4),
        "emissions_t": _r(emissions_kg / 1000.0, 3),
    }


def mix_plan(total_kwh: float, green_share: float) -> dict[str, float]:
    """绿电/电网电量的拆分。"""
    share = green_share / 100.0 if green_share > 1 else green_share
    share = min(max(share, 0.0), 1.0)
    return {
        "green_kwh": _r(total_kwh * share, 0),
        "grid_kwh": _r(total_kwh * (1 - share), 0),
        "green_share": share,
    }

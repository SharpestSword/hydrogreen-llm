"""智能体内核：大模型函数调用循环 + 无密钥时的确定性规划器。

设计要点
--------
1. **双模式**：配置了 API Key 时走大模型 + 工具调用（ReAct 风格循环）；
   未配置时走内置规划器，用规则完成意图识别、槽位抽取、工具编排与报告生成，
   保证离线、断网、答辩现场都能完整演示。
2. **数字只来自工具**：两种模式都通过 ``ToolBox`` 取得测算结果，杜绝模型编造数据。
3. **会话记忆**：记住上一次测算，支持"那换成四川呢"这类追问。
"""

from __future__ import annotations

import json
import re
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from . import catalog, engine, greenscale, prompts
from .kb import KnowledgeBase
from .llm import LLMClient, LLMConfig, LLMError
from .tools import ToolBox, energy, money, num

EventCallback = Callable[[dict[str, Any]], None]

_MAX_HISTORY = 8
_MAX_STEPS = 6


@dataclass
class AgentResult:
    answer: str
    mode: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    data: dict[str, Any] | None = None
    elapsed_ms: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "mode": self.mode,
            "steps": self.steps,
            "data": self.data,
            "elapsed_ms": self.elapsed_ms,
            "error": self.error,
        }


# ---------------------------------------------------------------------------- 槽位抽取
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-]+", "", text.lower())


def _cn_to_int(text: str) -> int | None:
    """解析“三十”“十五”“两”等简单中文数字。"""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text in _CN_DIGITS:
        return _CN_DIGITS[text]
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


class SlotExtractor:
    def __init__(self) -> None:
        self.model_keys = sorted(
            [(a, m) for m in catalog.all_models() for a in [m["id"], m["name"], *m.get("aliases", [])]],
            key=lambda x: -len(x[0]),
        )
        self.gpu_keys = sorted(
            [(a, g) for g in catalog.all_gpus() for a in [g["id"], g["name"], *g.get("aliases", [])]],
            key=lambda x: -len(x[0]),
        )
        self.region_keys = sorted(
            [(a, r) for r in catalog.all_regions() for a in [r["id"], r["name"], *r.get("aliases", [])]],
            key=lambda x: -len(x[0]),
        )
        self.station_keys = sorted(
            [(a, s) for s in catalog.all_stations() for a in [s["id"], s["name"], *s.get("aliases", [])]],
            key=lambda x: -len(x[0]),
        )

    @staticmethod
    def _hit(text: str, keys: list[tuple[str, dict]]) -> dict | None:
        low = text.lower()
        for alias, item in keys:
            if alias.lower() in low:
                return item
        return None

    def extract(self, text: str) -> dict[str, Any]:
        slots: dict[str, Any] = {}
        low = text.lower()

        model = self._hit(text, self.model_keys)
        if model is None:
            m = re.search(r"(\d+(?:\.\d+)?)\s*b(?![a-z0-9])", low)
            if m:
                try:
                    model = catalog.resolve_model(f"{m.group(1)}b")
                except LookupError:
                    model = None
        if model:
            slots["model"] = model

        gpu = self._hit(text, self.gpu_keys)
        if gpu:
            slots["gpu"] = gpu

        region = self._hit(text, self.region_keys)
        if region:
            slots["region"] = region

        station = self._hit(text, self.station_keys)
        if station:
            slots["station"] = station

        m = re.search(r"pue[^\d]{0,8}(\d+(?:\.\d+)?)", low)
        if m:
            slots["pue"] = float(m.group(1))

        if any(k in text for k in ("液冷", "冷板")):
            slots["cooling"] = "liquid"
        elif any(k in text for k in ("蒸发冷却", "先进风冷")):
            slots["cooling"] = "air-advanced"
        elif any(k in text for k in ("老旧", "存量机房")):
            slots["cooling"] = "legacy"
        elif "风冷" in text:
            slots["cooling"] = "air-typical"

        m = re.search(r"mfu[^\d]{0,8}(\d+(?:\.\d+)?)\s*%?", low)
        if m:
            val = float(m.group(1))
            slots["mfu"] = val / 100 if val > 1 else val

        m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:的)?\s*绿电", text) or re.search(
            r"绿电(?:占比|比例)?[^\d]{0,6}(\d+(?:\.\d+)?)\s*%", text
        )
        if m:
            slots["green_share"] = float(m.group(1)) / 100.0

        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:个)?(?:月|month)", low)
        if m:
            slots["duration_days"] = float(m.group(1)) * 30
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:天|日|days?)", low)
        if m:
            slots["duration_days"] = float(m.group(1))
        elif "半个月" in text:
            slots["duration_days"] = 15.0
        elif "一周" in text:
            slots["duration_days"] = 7.0
        elif "两周" in text:
            slots["duration_days"] = 14.0

        m = re.search(r"(\d+)\s*(?:张|块|卡)(?!时)", text)
        if m:
            slots["gpu_count"] = int(m.group(1))

        # 推理负载：每天 5000 万 token / 日均 1 亿 tokens
        pd = re.search(
            r"(?:每天|日均|每日|一天|日处理|daily)[^\d]{0,6}(\d+(?:\.\d+)?)\s*(万|亿)?\s*(?:个)?\s*tokens?",
            low,
        )
        if pd is None:
            pd = re.search(r"(\d+(?:\.\d+)?)\s*(万|亿)\s*(?:个)?\s*tokens?\s*(?:/|每)?\s*天", low)
        work = text
        if pd:
            value = float(pd.group(1))
            unit = pd.group(2)
            if unit == "亿":
                value *= 1e8
            elif unit == "万":
                value *= 1e4
            slots["tokens_per_day"] = value
            work = text[: pd.start()] + " " + text[pd.end() :]

        # 训练 token：15T / 15 万亿 / 3000 亿 / 200 亿（LoRA）
        train_ctx = any(k in work for k in ("训练", "预训练", "微调", "语料"))
        tokens = None
        mt = re.search(r"(\d+(?:\.\d+)?)\s*(?:万亿|t(?![a-z]))\s*(?:token|tokens|个token)?", work.lower())
        if mt:
            tokens = float(mt.group(1))
        elif train_ctx:
            mt = re.search(r"(\d+(?:\.\d+)?)\s*亿\s*(?:token|tokens|个token)?", work)
            if mt:
                tokens = float(mt.group(1)) / 1e4
            else:
                mt = re.search(r"(\d+(?:\.\d+)?)\s*万\s*(?:token|tokens|个token)", work)
                if mt:
                    tokens = float(mt.group(1)) / 1e8
        if tokens:
            slots["tokens_t"] = tokens

        # 待中和排放量
        m = re.search(r"(\d+(?:\.\d+)?)\s*万\s*吨", text)
        if m:
            slots["emissions_t"] = float(m.group(1)) * 1e4
        else:
            m = re.search(r"(\d+(?:\.\d+)?)\s*(?:吨|tco2e|tco₂e|t)(?![a-z])", low)
            if m:
                slots["emissions_t"] = float(m.group(1))

        if any(k in text for k in ("lora", "微调", "精调")):
            slots["mode"] = "lora"
        elif "继续预训练" in text or "增量预训练" in text:
            slots["mode"] = "finetune"

        return slots


# ---------------------------------------------------------------------------- 意图识别
_TRAIN_KEYS = ("训练", "预训练", "微调", "卡时", "多少卡", "多少张", "需要多少gpu", "算力", "训练成本", "要几张")
_INFER_KEYS = ("推理", "日均", "每天", "并发", "响应", "在线服务", "日处理", "每日")
_OFFSET_KEYS = ("中和", "抵消", "碳中和", "水电", "绿电", "碳汇", "净零", "零碳")
_COMPARE_KEYS = ("对比", "比较", "选型", "哪个", "还是", "区别", "差别", "怎么选")
_KNOW_KEYS = ("是什么", "为什么", "怎么", "如何", "原理", "规范", "介绍", "解释", "含义", "pue", "cue", "mfu", "wue", "绿证", "碳市场", "东数西算")


def classify(text: str) -> set[str]:
    low = text.lower()
    intents: set[str] = set()
    if any(k in low for k in _TRAIN_KEYS):
        intents.add("training")
    if any(k in low for k in _INFER_KEYS):
        intents.add("inference")
    if any(k in low for k in _OFFSET_KEYS):
        intents.add("offset")
    if any(k in low for k in _COMPARE_KEYS):
        intents.add("compare")
    if any(k in low for k in _KNOW_KEYS):
        intents.add("knowledge")
    if re.search(r"\d+\s*(?:%|b|t|亿|万)\s*(?:的)?\s*(?:模型|参数)", low) and not intents:
        intents.add("training")
    return intents


# ---------------------------------------------------------------------------- 智能体
class Agent:
    def __init__(
        self,
        kb: KnowledgeBase | None = None,
        toolbox: ToolBox | None = None,
        llm: LLMClient | None = None,
    ) -> None:
        self.kb = kb or KnowledgeBase()
        self.tools = toolbox or ToolBox(self.kb)
        self.extractor = SlotExtractor()
        self.client = llm
        if self.client is None:
            cfg = LLMConfig.from_env()
            self.client = LLMClient(cfg) if cfg else None
        self.memory: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------ 入口
    def run(
        self,
        message: str,
        history: list[dict[str, str]] | None = None,
        session_id: str = "default",
        on_event: EventCallback | None = None,
    ) -> AgentResult:
        started = time.perf_counter()
        message = (message or "").strip()
        if not message:
            return AgentResult(answer="请输入你想评估的问题。", mode="offline", elapsed_ms=0)

        if self.client is not None:
            try:
                result = self._run_llm(message, history or [], session_id, on_event)
                result.elapsed_ms = int((time.perf_counter() - started) * 1000)
                return result
            except LLMError as exc:
                result = self._run_offline(message, history or [], session_id, on_event)
                result.mode = "offline-fallback"
                result.error = str(exc)
                result.answer = (
                    f"> ℹ️ 大模型接口暂不可用（{exc}），已自动切换到内置规划器，结果仍然可用。\n\n"
                    + result.answer
                )
                result.elapsed_ms = int((time.perf_counter() - started) * 1000)
                return result

        result = self._run_offline(message, history or [], session_id, on_event)
        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        return result

    # ------------------------------------------------------------------ 大模型模式
    def _run_llm(
        self,
        message: str,
        history: list[dict[str, str]],
        session_id: str,
        on_event: EventCallback | None,
    ) -> AgentResult:
        assert self.client is not None
        messages: list[dict[str, Any]] = prompts.system_messages()
        trimmed = self._trim_history(history)
        messages.extend(trimmed)
        memory = self.memory.get(session_id)
        if memory:
            messages.append(
                {
                    "role": "system",
                    "content": "上一轮测算参数（可复用）：" + json.dumps(memory, ensure_ascii=False),
                }
            )
        messages.append({"role": "user", "content": message})

        steps: list[dict[str, Any]] = []
        last_data: dict[str, Any] | None = None
        final_text = ""

        for _ in range(_MAX_STEPS):
            t0 = time.perf_counter()
            msg = self.client.chat(messages, tools=self.tools.schemas)
            steps.append(
                {
                    "type": "llm",
                    "name": self.client.name,
                    "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                }
            )
            if on_event:
                on_event({"type": "llm", "name": self.client.name})

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                final_text = (msg.get("content") or "").strip()
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                fn = call.get("function", {})
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                t1 = time.perf_counter()
                result = self.tools.dispatch(name, args)
                elapsed = int((time.perf_counter() - t1) * 1000)
                steps.append(
                    {
                        "type": "tool",
                        "name": name,
                        "args": args,
                        "ok": result.get("ok", False),
                        "error": result.get("error"),
                        "elapsed_ms": elapsed,
                    }
                )
                if on_event:
                    on_event(
                        {"type": "tool", "name": name, "args": args, "ok": result.get("ok", False)}
                    )
                if result.get("ok"):
                    self._remember(session_id, name, args, result)
                    last_data = result.get("data") or last_data
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", ""),
                        "content": json.dumps(
                            {"ok": result.get("ok"), "summary": result.get("summary"), "error": result.get("error")},
                            ensure_ascii=False,
                        )[:6000],
                    }
                )

        if not final_text:
            final_text = (
                "抱歉，本轮未能完成推理（工具调用轮次超限）。请把问题拆成更小的一步，"
                "例如先问“70B 训练 15T token 需要多少卡”，再问“四川要多少水电中和”。"
            )

        return AgentResult(answer=final_text, mode="llm", steps=steps, data=last_data)

    # ------------------------------------------------------------------ 离线模式
    def _run_offline(
        self,
        message: str,
        history: list[dict[str, str]],
        session_id: str,
        on_event: EventCallback | None,
    ) -> AgentResult:
        slots = self.extractor.extract(message)
        intents = classify(message)
        steps: list[dict[str, Any]] = []
        memory = self.memory.get(session_id)

        if self._is_greeting(message):
            return AgentResult(answer=self._help_text(), mode="offline", steps=steps, data=None)

        slots = self._inherit(slots, memory)

        # 省略主语的追问（"那换成云南呢？"）沿用上一轮任务类型
        if not intents and memory:
            kind = memory.get("kind")
            if kind in ("training", "inference"):
                intents.add(kind)
            if memory.get("offset"):
                intents.add("offset")

        # 有测算意图但没识别出明确任务：引导用户补充参数
        if not intents and any(k in message for k in ("算", "电", "卡", "耗", "模型", "gpu", "成本")):
            intents.add("training")

        # 情景 0：概念/方法类问题，且没有可测算的槽位 → 直接走知识库
        if (
            "knowledge" in intents
            and not slots.get("model")
            and not slots.get("emissions_t")
            and not slots.get("tokens_per_day")
        ):
            return self._run_knowledge(message, steps, on_event)

        # 情景 1：选型对比（必须真的提到 2 个以上模型，或明确说"对比/选型"）
        if "compare" in intents:
            models_text = self._models_in_text(message)
            explicit = any(k in message for k in ("对比", "比较", "选型", "怎么选"))
            if len(models_text) < 2 and not explicit:
                return self._run_knowledge(message, steps, on_event)
            if len(models_text) < 2:
                models_text = ["qwen2.5-7b", "qwen2.5-32b", "qwen2.5-72b"]
            args = {
                "models": [m["id"] if isinstance(m, dict) else m for m in models_text],
                "gpu": slots.get("gpu", {}).get("id", "h100-80g") if slots.get("gpu") else "h100-80g",
                "region": slots.get("region", {}).get("id", "全国") if slots.get("region") else "全国",
            }
            if slots.get("tokens_t"):
                args["tokens_t"] = slots["tokens_t"]
            if slots.get("duration_days"):
                args["duration_days"] = slots["duration_days"]
            if slots.get("mode"):
                args["mode"] = slots["mode"]
            result = self._call_tool("compare_models", args, steps, on_event)
            if not result.get("ok"):
                return AgentResult(answer=self._err_text(result), mode="offline", steps=steps)
            answer = self._compose_compare(result["data"], result["summary"], args, message)
            self.memory[session_id] = {"kind": "compare", "args": args}
            return AgentResult(answer=answer, mode="offline", steps=steps, data=result["data"])

        # 情景 2：只问中和，且直接给出了排放量
        if "offset" in intents and slots.get("emissions_t") and not slots.get("model"):
            args = {
                "emissions_t": slots["emissions_t"],
                "region": (slots.get("region") or {}).get("id", "全国"),
            }
            if slots.get("station"):
                args["station"] = slots["station"]["id"]
            result = self._call_tool("plan_green_offset", args, steps, on_event)
            if not result.get("ok"):
                return AgentResult(answer=self._err_text(result), mode="offline", steps=steps)
            answer = (
                f"### 碳中和方案\n\n对 **{num(slots['emissions_t'], 0)} tCO₂e** 的排放，"
                f"在 **{(slots.get('region') or {}).get('name', '全国平均')}** 电网下测算如下：\n\n"
                + result["summary"]
                + "\n\n"
                + self._interpret_offset(result["data"], None)
            )
            return AgentResult(answer=answer, mode="offline", steps=steps, data=result["data"])

        # 情景 3：训练 / 推理（可能与中和串联）
        est_result = None
        if "inference" in intents and "training" not in intents:
            if not slots.get("model"):
                return AgentResult(
                    answer=self._ask_model_text("推理"), mode="offline", steps=steps
                )
            if not slots.get("tokens_per_day"):
                return AgentResult(
                    answer=self._ask_tokens_text(), mode="offline", steps=steps
                )
            args = {
                "model": slots["model"]["id"],
                "tokens_per_day": slots["tokens_per_day"],
                "gpu": (slots.get("gpu") or {}).get("id", "h100-80g"),
                "region": (slots.get("region") or {}).get("id", "全国"),
                "pue": slots.get("pue", 1.25),
            }
            if slots.get("cooling"):
                args["cooling"] = slots["cooling"]
            if slots.get("green_share") is not None:
                args["green_share"] = slots["green_share"]
            result = self._call_tool("estimate_inference", args, steps, on_event)
            if not result.get("ok"):
                return AgentResult(answer=self._err_text(result), mode="offline", steps=steps)
            est_result = result
            self.memory[session_id] = {"kind": "inference", "args": args}
        elif "training" in intents or "offset" in intents:
            if not slots.get("model"):
                return AgentResult(
                    answer=self._ask_model_text("训练"), mode="offline", steps=steps
                )
            if not slots.get("tokens_t"):
                slots["tokens_t"] = float(slots["model"]["default_train_tokens_t"])
            args = {
                "model": slots["model"]["id"],
                "tokens_t": slots["tokens_t"],
                "gpu": (slots.get("gpu") or {}).get("id", "h100-80g"),
                "region": (slots.get("region") or {}).get("id", "全国"),
                "mfu": slots.get("mfu", 0.40),
                "pue": slots.get("pue", 1.25),
            }
            if slots.get("duration_days"):
                args["duration_days"] = slots["duration_days"]
            if slots.get("gpu_count"):
                args["gpu_count"] = slots["gpu_count"]
            if slots.get("cooling"):
                args["cooling"] = slots["cooling"]
            if slots.get("green_share") is not None:
                args["green_share"] = slots["green_share"]
            if slots.get("mode"):
                args["mode"] = slots["mode"]
            result = self._call_tool("estimate_training", args, steps, on_event)
            if not result.get("ok"):
                return AgentResult(answer=self._err_text(result), mode="offline", steps=steps)
            est_result = result
            self.memory[session_id] = {"kind": "training", "args": args}

        if est_result is not None:
            est = engine.Estimate(**est_result["data"])
            sections = [self._intro_training(est, message)]
            sections.append(est_result["summary"])
            sections.append(self._interpret(est))
            sections.append(self._assumptions(est))
            offset_data = None
            if "offset" in intents and est.emissions_t > 0:
                off_args = {
                    "emissions_t": est.emissions_t,
                    "region": est.region["id"],
                    "include_lifecycle": True,
                }
                if slots.get("station"):
                    off_args["station"] = slots["station"]["id"]
                off = self._call_tool("plan_green_offset", off_args, steps, on_event)
                if off.get("ok"):
                    offset_data = off["data"]
                    sections.append("")
                    sections.append(off["summary"])
                    sections.append(self._interpret_offset(off["data"], est))
                    self.memory[session_id]["offset"] = off_args
            sections.append(self._suggestions(est, offset_data))
            data = {"estimate": est.to_dict(), "offset": offset_data}
            return AgentResult(
                answer="\n\n".join(s for s in sections if s),
                mode="offline",
                steps=steps,
                data=data,
            )

        # 情景 4：概念/方法类 → 知识库
        return self._run_knowledge(message, steps, on_event)

    # ------------------------------------------------------------------ 知识库问答
    def _run_knowledge(
        self, message: str, steps: list[dict[str, Any]], on_event: EventCallback | None
    ) -> AgentResult:
        acronyms = [a.upper() for a in re.findall(r"\b[A-Z]{2,6}\b", message)]
        unique = list(dict.fromkeys(acronyms))
        if len(unique) >= 2:
            concept = self._concept_compare(unique)
            if concept is not None:
                steps.append({"type": "tool", "name": "search_knowledge", "args": {"query": message}, "ok": True, "elapsed_ms": 0})
                return AgentResult(answer=concept, mode="offline", steps=steps)

        result = self._call_tool("search_knowledge", {"query": message, "top_k": 4}, steps, on_event)
        hits = (result.get("data") or {}).get("hits") or []
        if not result.get("ok") or not hits:
            return AgentResult(
                answer=(
                    "这个问题我暂时没有在知识库中找到依据。你可以换一种问法，例如：\n\n"
                    "- `PUE 和 CUE 有什么区别？`\n"
                    "- `70B 模型训练 15 万亿 token 需要多少卡？`\n"
                    "- `水电的碳排放因子是多少？`\n\n"
                    "也可以直接给出模型规模、地区与训练天数，我来做定量测算。"
                ),
                mode="offline",
                steps=steps,
            )
        lead = self._digest("\n".join(h["text"] for h in hits[:3]), message)
        body = result["summary"]
        answer = (
            f"### 结论\n\n{lead}\n\n{body}\n\n"
            f"> 以上内容来自本地知识库（已收录 {self.kb.stats()['documents']} 篇文档 / "
            f"{self.kb.stats()['chunks']} 个片段），可继续追问具体计算或方案。"
        )
        return AgentResult(
            answer=answer, mode="offline", steps=steps, data={"knowledge": hits}
        )

    # ------------------------------------------------------------------ 组合回答
    def _intro_training(self, est: engine.Estimate, message: str) -> str:
        c, e = est.compute, est.energy
        if est.scenario == "inference":
            return (
                f"### 结论\n\n"
                f"为 **{est.model['name']}** 提供日均 **{num(est.params['tokens_per_day'] / 1e6, 1)} M token** "
                f"的推理服务，需 **{num(c['gpu_count'])} 张 {est.gpu['name']}**（{est.params['cluster_tps']:.0f} token/s）。\n\n"
                f"年耗电 **{energy(e['facility_kwh'])}**，在 **{est.region['name']}** 电网下年排放 "
                f"**{num(est.carbon['emissions_t'], 1)} tCO₂e**，电费约 **{money(est.cost['electricity_cny'])}**。"
            )
        scope = f"{num(c['gpu_count'])} 张 {est.gpu['name']}"
        return (
            f"### 结论\n\n"
            f"训练 **{est.model['name']}**（{est.params['tokens_t']:g} 万亿 token，"
            f"{est.params['training_mode']}）约需 **{num(c['gpu_hours'])} GPU 卡时**；"
            f"按 {c['duration_days']:g} 天完成需 **{scope}**。\n\n"
            f"总用电 **{energy(e['facility_kwh'])}**，在 **{est.region['name']}** 电网下产生 "
            f"**{num(est.carbon['emissions_t'], 1)} tCO₂e** 碳排放，电费约 **{money(est.cost['electricity_cny'])}**。"
        )

    def _interpret(self, est: engine.Estimate) -> str:
        c, e, g = est.compute, est.energy, est.carbon
        lines = ["### 结果解读"]
        if est.scenario == "inference":
            lines.append(
                f"- 单 token 能耗 **{c['wh_per_1k_tokens']:g} Wh / 1k tokens**，"
                f"日耗电 **{energy(e['daily_kwh'])}**，日均活跃时长 {c['active_hours_per_day']:g} 小时。"
            )
            lines.append(
                f"- 年处理 **{num(c['tokens_total'] / 1e9, 1)} B token**，"
                f"对应碳强度 **{g['effective_factor']:.4f} kgCO₂/kWh**。"
            )
            lines.append(
                f"- 同等负载迁往云南（0.1974）年排放可降至约 "
                f"**{num(est.facility_kwh * 0.1974 / 1000, 1)} tCO₂e**。"
            )
            return "\n".join(lines)

        tokens = est.params["tokens_t"] * 1e12
        per_million = e["facility_kwh"] / max(tokens / 1e6, 1)
        lines.append(
            f"- 分摊到每百万训练 token 的耗电约 **{per_million:.2f} kWh**，"
            f"相当于 {per_million * est.region['grid_factor']:.3f} kgCO₂。"
        )
        if est.params.get("mode") != "lora":
            lines.append(
                f"- 单卡平均能耗 **{num(e['per_gpu_kwh'])} kWh**，"
                f"折合满载运行 **{est.compute['duration_hours']:g} 小时**（含 PUE 与配套开销）。"
            )
        ref = est.model.get("reference_gpu_hours")
        if ref:
            delta = (c["gpu_hours"] - ref) / ref
            lines.append(
                f"- 与公开披露的 {num(ref)} {est.model.get('reference_gpu')} 卡时相比，"
                f"本次估算{'高' if delta > 0 else '低'} **{abs(delta):.0%}**"
                f"（差异主要来自 MFU 取值与统计口径）。"
            )
        lines.append(
            f"- 碳排放强度 **{g['effective_factor']:.4f} kgCO₂/kWh**，"
            f"同等任务迁往云南（0.1974）可降至约 **{num(est.facility_kwh * 0.1974 / 1000, 1)} tCO₂e**。"
        )
        lines.append(
            f"- 相当于 **{num(est.emissions_t / 18.3 * 1000, 0)} 棵树** 一年的固碳量，"
            f"或 **{num(est.emissions_t * 1000 / 0.95, 0)} kWh** 煤电的排放。"
        )
        return "\n".join(lines)

    def _interpret_offset(self, plan: dict[str, Any], est: engine.Estimate | None) -> str:
        p = plan["primary"]
        alt = plan["alternatives"]
        lines = ["### 中和方案解读"]
        lines.append(
            f"- 推荐 **{p['name']}**（{p['province']}，装机 {num(p['capacity_mw'])} MW）："
            f"满发 **{p['full_load_hours']:.2f} 小时**即可提供所需绿电，"
            f"过流水量约 **{num(p['water_wan_m3'], 1)} 万 m³**。"
        )
        if len(plan["options"]) > 1:
            others = "、".join(
                f"{o['name']}（{o['full_load_hours']:.2f} h）" for o in plan["options"][1:3]
            )
            lines.append(f"- 备选电站：{others}，可按调度可用性灵活组合。")
        lines.append(
            f"- 若改自建新能源：约需光伏 **{alt['pv_mw']:.1f} MW** 或风电 **{alt['wind_mw']:.1f} MW**；"
            f"若走碳市场，按 80 元/t 计约 **{money(alt['carbon_market_cny'])}**。"
        )
        if est and est.emissions_t:
            lines.append(
                f"- 水电中和后，本项目范围二排放可由 **{num(est.carbon['baseline_emissions_t'], 1)} tCO₂e** "
                f"降至接近 **0**（仅剩水电自身生命周期排放与建设隐含碳）。"
            )
        return "\n".join(lines)

    def _assumptions(self, est: engine.Estimate) -> str:
        return "### 测算假设\n\n" + "\n".join(f"- {a}" for a in est.assumptions)

    def _suggestions(self, est: engine.Estimate, offset: dict[str, Any] | None) -> str:
        tips: list[str] = []
        if est.scenario == "training":
            if est.params["params_total_b"] >= 70 and est.params["training_mode"] == "pretrain":
                tips.append(
                    "**降规模**：行业模型通常不需要全量预训练，改用 14B/32B 基座 + LoRA，"
                    "训练算力可下降 1~2 个数量级，碳排相应降到十吨级。"
                )
            if est.params["pue"] > 1.30:
                tips.append(
                    f"**改制冷**：当前 PUE {est.params['pue']:.2f}，改造为冷板液冷（PUE≈1.15）可再省 "
                    f"约 {(1 - 1.15 / est.params['pue']):.0%} 的电与碳。"
                )
            if est.region["grid_factor"] > 0.6:
                tips.append(
                    "**换选址**：当前电网因子偏高，迁往四川/云南/青海等水电富集枢纽节点，"
                    "碳排可下降 50%~75%。"
                )
            if est.params["mfu"] < 0.35:
                tips.append("**提效率**：MFU 偏低，可启用 FlashAttention、混合精度与更优并行切分，MFU 每提升 5 个百分点约省 12% 算力。")
        if est.scenario == "inference":
            tips.append("**按需伸缩**：汛期扩容、非汛期缩容，避免推理集群长期低负载空转。")
            tips.append("**量化部署**：INT8/INT4 量化可把显存与带宽需求降低 30%~50%，单 token 能耗同步下降。")
        if offset is None and est.emissions_t > 0:
            tips.append("**配绿电**：与西南水电签订丰水期 PPA，或购买绿证，可把范围二排放压到接近零。")
        if not tips:
            tips.append("**持续监测**：上线后按季度复核实际 PUE 与 token 能耗，校准估算参数。")
        return "### 绿色优化建议\n\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(tips, 1))

    def _compose_compare(
        self, data: dict[str, Any], summary: str, args: dict[str, Any], message: str
    ) -> str:
        items = (data or {}).get("items") or []
        if not items:
            return "未获得对比数据。"
        smallest = min(items, key=lambda x: x["carbon"]["emissions_t"])
        target = max(items, key=lambda x: x["carbon"]["emissions_t"])
        lines = [
            "### 选型建议",
            "",
            f"以相同训练 token、{args.get('gpu', 'h100-80g')}、{args.get('region', '全国')} 口径对比："
            f"**{smallest['model']['name']}** 的碳排放最低（{num(smallest['carbon']['emissions_t'], 1)} tCO₂e），"
            f"仅为 **{target['model']['name']}** 的 "
            f"{smallest['carbon']['emissions_t'] / max(target['carbon']['emissions_t'], 0.01):.0%}。",
            "",
            summary,
            "",
            "### 选择原则",
            "- 规程问答、值班助手等语言层任务：**7B~14B + RAG** 足够，不必上 70B；",
            "- 需要复杂调度推理、长上下文水文序列：**32B** 是性价比拐点；",
            "- 只有确有效果瓶颈时才上 70B 以上，且优先用 **MoE** 降低激活算力；",
            "- 无论选哪个规模，都建议先做 LoRA 微调验证收益，再决定是否扩大训练。",
        ]
        return "\n".join(lines)

    def _concept_compare(self, acronyms: list[str]) -> str | None:
        """对 "PUE 和 CUE 有什么区别" 这类多指标问题，直接从知识库抽取定义做对照。"""
        lines: list[tuple[str, str]] = []
        for chunk in self.kb.chunks:
            for raw in chunk.text.splitlines():
                line = re.sub(r"^[-*·]\s*", "", raw.strip())
                if line:
                    lines.append((chunk.title, line))

        rows: list[tuple[str, str, str]] = []
        sources: list[str] = []
        for acronym in acronyms:
            pattern = re.compile(rf"^{re.escape(acronym)}\s*[=＝]")
            hit = next(((t, ln) for t, ln in lines if pattern.match(ln)), None)
            if hit is None:
                continue
            title, line = hit
            body = line.split("。")[0].strip()
            detail = line.split("。", 1)[1].strip() if "。" in line else ""
            rows.append((acronym, body, detail[:120]))
            if title not in sources:
                sources.append(title)
        if len(rows) < 2:
            return None

        table = "\n".join(f"| **{a}** | {b} | {c} |" for a, b, c in rows)
        relation = ""
        sentences = [s.strip() for _, line in lines for s in line.split("。") if s.strip()]
        candidates = [s for s in sentences if all(a in s for a in acronyms)]
        if candidates:
            relation = next((s for s in candidates if "×" in s), candidates[0]) + "。"
        tips = self._concept_tips(acronyms)
        return (
            "### 结论\n\n"
            "| 指标 | 定义 | 补充说明 |\n| --- | --- | --- |\n"
            f"{table}\n\n"
            + (f"**两者关系**：{relation}\n\n" if relation else "")
            + "### 工程含义\n\n"
            + "\n".join(f"- {t}" for t in tips)
            + f"\n\n> 定义摘自知识库：{'、'.join(sources)}。"
        )

    @staticmethod
    def _concept_tips(acronyms: list[str]) -> list[str]:
        s = set(acronyms)
        if {"PUE", "CUE"} <= s:
            return [
                "**PUE 管“用多少电”，CUE 管“这些电排多少碳”**：CUE = PUE × 电网排放因子。",
                "只降 PUE 不改电源结构，碳排下降有限；迁往水电富集地区（如云南、四川）可让 CUE 直接下降 50%~75%。",
                "对外披露时建议同时给出 PUE 与 CUE，避免“低 PUE 高碳”的绿色假象。",
            ]
        if {"PUE", "WUE"} <= s:
            return [
                "蒸发冷却可以降低 PUE，但会显著抬高 WUE，在西北、华北等缺水地区需做权衡。",
                "液冷方案的 PUE 与 WUE 通常同时较优，是新建智算中心的主流选择。",
            ]
        if {"MFU", "PUE"} <= s:
            return [
                "MFU 决定“算力用得多满”，PUE 决定“设施损耗多少”，两者相乘决定最终的每 token 能耗。",
                "MFU 每提升 5 个百分点约省 12% 训练算力；PUE 从 1.4 降到 1.15 约省 18% 总用电。",
            ]
        return [
            "两个指标分别刻画算力系统的不同环节，优化时应先明确瓶颈在“用电量”还是“排放强度”。",
        ]

    # ------------------------------------------------------------------ 工具与会话
    def _call_tool(
        self,
        name: str,
        args: dict[str, Any],
        steps: list[dict[str, Any]],
        on_event: EventCallback | None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        result = self.tools.dispatch(name, args)
        steps.append(
            {
                "type": "tool",
                "name": name,
                "args": args,
                "ok": result.get("ok", False),
                "error": result.get("error"),
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            }
        )
        if on_event:
            on_event({"type": "tool", "name": name, "args": args, "ok": result.get("ok", False)})
        return result

    def _remember(self, session_id: str, name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        if name == "estimate_training":
            self.memory[session_id] = {"kind": "training", "args": args}
        elif name == "estimate_inference":
            self.memory[session_id] = {"kind": "inference", "args": args}
        elif len(self.memory) > 500:
            self.memory.clear()

    def _inherit(self, slots: dict[str, Any], memory: dict[str, Any] | None) -> dict[str, Any]:
        if not memory:
            return slots
        args = memory.get("args") or {}
        if memory.get("kind") in ("training", "inference"):
            if not slots.get("model") and args.get("model"):
                try:
                    slots["model"] = catalog.resolve_model(args["model"])
                except LookupError:
                    pass
            if not slots.get("region") and args.get("region"):
                try:
                    slots["region"] = catalog.resolve_region(args["region"])
                except LookupError:
                    pass
            if memory.get("kind") == "training" and not slots.get("tokens_t") and args.get("tokens_t"):
                slots["tokens_t"] = args["tokens_t"]
            if memory.get("kind") == "inference" and not slots.get("tokens_per_day") and args.get("tokens_per_day"):
                slots["tokens_per_day"] = args["tokens_per_day"]
        return slots

    def _models_in_text(self, text: str) -> list[dict[str, Any]]:
        low = text.lower()
        found: list[dict[str, Any]] = []
        for model in catalog.all_models():
            keys = [model["id"], model["name"], *model.get("aliases", [])]
            if any(k.lower() in low for k in keys if len(k) >= 2):
                if model not in found:
                    found.append(model)
        return found

    def _trim_history(self, history: list[dict[str, str]]) -> list[dict[str, str]]:
        trimmed: list[dict[str, str]] = []
        total = 0
        for item in reversed(history[-_MAX_HISTORY:]):
            content = str(item.get("content", ""))[:1500]
            total += len(content)
            if total > 4000:
                break
            if item.get("role") in ("user", "assistant"):
                trimmed.append({"role": item["role"], "content": content})
        return list(reversed(trimmed))

    # ------------------------------------------------------------------ 文案
    @staticmethod
    def _is_greeting(text: str) -> bool:
        pattern = (
            r"^(你好|您好|hi|hello|hey|在吗|在不在|早上好|下午好|晚上好|谢谢|感谢|再见|"
            r"你是谁|怎么用|使用说明|帮助|help)[!！,，。.？?\s]*$"
        )
        return bool(re.match(pattern, text.strip(), flags=re.IGNORECASE))

    @staticmethod
    def _digest(text: str, query: str = "", limit: int = 240) -> str:
        """从知识库片段中提炼最贴合问题的一句结论。"""
        from .kb import tokenize

        q_tokens = {t for t in tokenize(query) if len(t) >= 2} if query else set()
        best_line, best_score = "", -1.0
        for line in text.splitlines():
            line = line.strip()
            if len(line) < 10 or line.startswith(("#", "|", "---", ">")):
                continue
            clean = re.sub(r"^[-*·]\s*", "", line)
            score = sum(1 for t in q_tokens if t in clean.lower())
            score = score / (len(clean) ** 0.25)
            if score > best_score:
                best_line, best_score = clean, score
        if best_line:
            return best_line[:limit]
        lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
        return (lines[0] if lines else "")[:limit]

    @staticmethod
    def _err_text(result: dict[str, Any]) -> str:
        return (
            "### 测算未完成\n\n"
            f"工具返回错误：`{result.get('error') or '未知错误'}`\n\n"
            "请检查模型名称、参数量或地区是否在支持范围内，例如："
            "`qwen2.5-32b`、`llama3.1-70b`、`四川`。"
        )

    @staticmethod
    def _ask_model_text(scene: str) -> str:
        return (
            f"### 需要补充模型信息\n\n"
            f"做{scene}测算前，请告诉我模型规模，例如：\n\n"
            "- `Qwen2.5-32B`、`Llama 3.1 70B` 或直接写 `70B`\n"
            "- 行业微调可说明 `LoRA 微调 200 亿 token`\n\n"
            "同时可以补充：GPU 型号（默认 H100）、部署省份（默认全国）、计划天数。"
        )

    @staticmethod
    def _ask_tokens_text() -> str:
        return (
            "### 需要补充推理负载\n\n"
            "请给出日均 token 处理量，例如：`每天 5000 万 token`。\n\n"
            "若你是从用户量估算，可按“日活用户数 × 每人每天 10 次 × 每次 800 token”粗算。"
        )

    def _help_text(self) -> str:
        return prompts.welcome_text().replace("**", "**")

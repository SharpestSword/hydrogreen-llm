"""智能体端到端测试（离线规划器模式）。"""

from __future__ import annotations

import unittest

from hydrogreen.agent import Agent, SlotExtractor, classify


class IntentTest(unittest.TestCase):
    def test_classify(self) -> None:
        self.assertIn("training", classify("70B 模型训练 15T token 需要多少卡"))
        self.assertIn("inference", classify("每天 5000 万 token 推理"))
        self.assertIn("offset", classify("需要多少水电来中和"))
        self.assertIn("compare", classify("对比一下 7B 和 70B"))

    def test_slots(self) -> None:
        slots = SlotExtractor().extract("70B 模型训练 15 万亿 token，30 天，H100，四川，PUE 1.15，绿电 60%")
        self.assertEqual(slots["model"]["id"], "llama3.1-70b")
        self.assertEqual(slots["tokens_t"], 15.0)
        self.assertEqual(slots["duration_days"], 30.0)
        self.assertEqual(slots["gpu"]["id"], "h100-80g")
        self.assertEqual(slots["region"]["id"], "四川")
        self.assertAlmostEqual(slots["pue"], 1.15)
        self.assertAlmostEqual(slots["green_share"], 0.6)


class AgentFlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = Agent()
        self.agent.client = None  # 强制离线模式

    def run_q(self, q: str, sid: str = "t") -> tuple[str, dict]:
        result = self.agent.run(q, session_id=sid)
        self.assertEqual(result.mode, "offline")
        return result.answer, result.to_dict()

    def test_training_question(self) -> None:
        answer, payload = self.run_q("70B 模型训练 15 万亿 token，30 天完成，需要多少张 H100？", "a1")
        names = [s["name"] for s in payload["steps"]]
        self.assertIn("estimate_training", names)
        self.assertIn("卡时", answer)
        self.assertIn("tCO₂e", answer)
        self.assertEqual(payload["data"]["estimate"]["scenario"], "training")
        self.assertGreater(payload["data"]["estimate"]["compute"]["gpu_count"], 1000)

    def test_training_then_offset_in_one_turn(self) -> None:
        answer, payload = self.run_q(
            "70B 训练 15 万亿 token，30 天完成，在四川部署，需要多少水电来中和？", "a2"
        )
        names = [s["name"] for s in payload["steps"]]
        self.assertEqual(names, ["estimate_training", "plan_green_offset"])
        self.assertIn("满发", answer)
        self.assertIsNotNone(payload["data"]["offset"])

    def test_follow_up_reuses_context(self) -> None:
        self.run_q("70B 训练 15 万亿 token，30 天完成，在四川部署，需要多少水电来中和？", "a3")
        answer, payload = self.run_q("那如果换成云南呢？", "a3")
        names = [s["name"] for s in payload["steps"]]
        self.assertIn("estimate_training", names)
        self.assertIn("云南", answer)

    def test_knowledge_question(self) -> None:
        answer, payload = self.run_q("PUE 和 CUE 有什么区别？", "a4")
        self.assertIn("search_knowledge", [s["name"] for s in payload["steps"]])
        self.assertIn("知识库", answer)

    def test_compare(self) -> None:
        answer, payload = self.run_q("对比一下 7B、32B、72B 的选型", "a5")
        self.assertIn("compare_models", [s["name"] for s in payload["steps"]])
        self.assertEqual(len(payload["data"]["items"]), 3)
        self.assertIn("选型建议", answer)

    def test_offset_only(self) -> None:
        answer, payload = self.run_q("中和 5000 吨碳排放需要多少水电？", "a6")
        self.assertEqual([s["name"] for s in payload["steps"]], ["plan_green_offset"])
        self.assertIn("三峡", answer)

    def test_help(self) -> None:
        answer, payload = self.run_q("你好", "a7")
        self.assertIn("水智绿算", answer)
        self.assertEqual(payload["steps"], [])

    def test_greeting_without_intent_is_helpful(self) -> None:
        answer, _ = self.run_q("在吗", "a8")
        self.assertTrue(len(answer) > 20)


if __name__ == "__main__":
    unittest.main()

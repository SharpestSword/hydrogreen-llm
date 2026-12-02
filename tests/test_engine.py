"""计算内核单元测试：公式一致性、边界条件与告警。"""

from __future__ import annotations

import json
import math
import unittest

from hydrogreen import engine


class TrainingEstimateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.est = engine.estimate_training(
            model="llama3.1-70b",
            tokens_t=15,
            gpu="h100-80g",
            duration_days=30,
            mfu=0.40,
            pue=1.25,
            region="四川",
        )

    def test_flops_follow_6nd(self) -> None:
        expected = 6 * 70.6e9 * 15e12
        self.assertAlmostEqual(self.est.compute["flops"] / expected, 1.0, places=3)

    def test_gpu_hours_consistent(self) -> None:
        flops = self.est.compute["flops"]
        hours = flops / (494e12 * 0.40 * 3600)
        self.assertAlmostEqual(self.est.compute["gpu_hours"] / hours, 1.0, places=2)

    def test_gpu_count_fills_duration(self) -> None:
        self.assertEqual(self.est.compute["gpu_count"], math.ceil(self.est.compute["gpu_hours"] / 720))
        self.assertAlmostEqual(self.est.compute["duration_days"], 30.0, places=2)

    def test_energy_chain(self) -> None:
        it_kwh = self.est.power["it_power_kw"] * 720
        self.assertAlmostEqual(self.est.energy["it_kwh"] / it_kwh, 1.0, places=2)
        self.assertAlmostEqual(
            self.est.energy["facility_kwh"] / (self.est.energy["it_kwh"] * 1.25), 1.0, places=2
        )

    def test_carbon_chain(self) -> None:
        expected = self.est.energy["facility_kwh"] * 0.2714 / 1000
        self.assertAlmostEqual(self.est.carbon["emissions_t"] / expected, 1.0, places=2)

    def test_range_is_plausible(self) -> None:
        # 与 Meta 披露的 640 万 H100 卡时同量级
        self.assertGreater(self.est.compute["gpu_hours"], 5e6)
        self.assertLess(self.est.compute["gpu_hours"], 1.2e7)

    def test_json_serializable(self) -> None:
        payload = json.dumps(self.est.to_dict(), ensure_ascii=False)
        self.assertIn("emissions_t", payload)


class GreenShareTest(unittest.TestCase):
    def test_full_green_means_zero_emission(self) -> None:
        est = engine.estimate_training(
            model="qwen2.5-32b", tokens_t=1, gpu_count=64, region="河北", green_share=1.0
        )
        self.assertEqual(est.carbon["emissions_t"], 0.0)
        self.assertGreater(est.carbon["saved_t"], 0)

    def test_green_share_percent_input(self) -> None:
        est = engine.estimate_training(
            model="qwen2.5-32b", tokens_t=1, gpu_count=64, region="河北", green_share=80
        )
        self.assertAlmostEqual(est.params["green_share"], 0.8, places=4)
        self.assertAlmostEqual(
            est.carbon["effective_factor"], est.carbon["grid_factor"] * 0.2, places=4
        )


class InferenceEstimateTest(unittest.TestCase):
    def test_daily_and_annual(self) -> None:
        est = engine.estimate_inference(
            model="llama3.1-70b", tokens_per_day=5e7, gpu="h100-80g", region="全国"
        )
        self.assertGreater(est.energy["daily_kwh"], 0)
        self.assertAlmostEqual(est.energy["facility_kwh"], est.energy["daily_kwh"] * 365, delta=10)
        self.assertGreater(est.compute["wh_per_1k_tokens"], 0.05)
        self.assertLess(est.compute["wh_per_1k_tokens"], 10)

    def test_load_beyond_capacity_scales_replicas(self) -> None:
        est = engine.estimate_inference(
            model="qwen2.5-7b", tokens_per_day=1e10, gpu="h100-80g"
        )
        self.assertGreater(est.params["replicas"], 1)
        self.assertTrue(any("副本" in w for w in est.warnings))


class EdgeCaseTest(unittest.TestCase):
    def test_invalid_inputs(self) -> None:
        with self.assertRaises(ValueError):
            engine.estimate_training(model="qwen2.5-7b", tokens_t=0)
        with self.assertRaises(ValueError):
            engine.estimate_inference(model="qwen2.5-7b", tokens_per_day=0)

    def test_unknown_model(self) -> None:
        with self.assertRaises(LookupError):
            engine.estimate_training(model="不存在的模型xyz")

    def test_memory_warning(self) -> None:
        est = engine.estimate_training(model="qwen2.5-72b", tokens_t=1, gpu_count=1)
        self.assertTrue(any("显存不足" in w for w in est.warnings))

    def test_gpu_count_given_backsolves_days(self) -> None:
        est = engine.estimate_training(model="qwen2.5-7b", tokens_t=1, gpu_count=8)
        self.assertEqual(est.compute["gpu_count"], 8)
        self.assertGreater(est.compute["duration_days"], 0)


if __name__ == "__main__":
    unittest.main()

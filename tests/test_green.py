"""绿电与水电中和模型测试。"""

from __future__ import annotations

import unittest

from hydrogreen import greenscale


class WaterTest(unittest.TestCase):
    def test_water_per_kwh_decreases_with_head(self) -> None:
        low = greenscale.water_per_kwh(80, 0.88)
        high = greenscale.water_per_kwh(202, 0.90)
        self.assertGreater(low, high)
        self.assertAlmostEqual(low, 3.6e6 / (1000 * 9.81 * 80 * 0.88), places=6)

    def test_known_anchor(self) -> None:
        # 100m 水头、88% 效率 ≈ 4.17 m³/kWh
        self.assertAlmostEqual(greenscale.water_per_kwh(100, 0.88), 4.17, delta=0.02)


class OffsetTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = greenscale.plan_offset(5000, region="全国", station="白鹤滩")

    def test_required_energy_balances(self) -> None:
        kwh = greenscale.required_green_kwh(5000, 0.5568, 0.024)
        self.assertAlmostEqual(self.plan["required_kwh"], kwh, delta=1)
        # 不计水电自身排放时应更少
        self.assertLess(self.plan["keep_it_simple_kwh"], self.plan["required_kwh"])

    def test_station_conversion(self) -> None:
        opt = self.plan["primary"]
        self.assertEqual(opt["id"], "baihetan")
        self.assertAlmostEqual(opt["full_load_hours"], self.plan["required_kwh"] / 16_000_000, delta=0.002)
        self.assertGreater(opt["water_m3"], 0)

    def test_alternatives(self) -> None:
        alt = self.plan["alternatives"]
        self.assertGreater(alt["pv_mw"], alt["wind_mw"])  # 光伏利用小时更低，需要更大装机
        self.assertGreater(alt["trees"], 0)

    def test_region_affects_requirement(self) -> None:
        yunnan = greenscale.plan_offset(5000, region="云南")
        hebei = greenscale.plan_offset(5000, region="河北")
        self.assertGreater(yunnan["required_kwh"], hebei["required_kwh"])

    def test_negative_rejected(self) -> None:
        with self.assertRaises(ValueError):
            greenscale.plan_offset(-1)

    def test_energy_to_emissions(self) -> None:
        out = greenscale.energy_to_emissions(1_000_000, region="四川", green_share=0.5)
        self.assertAlmostEqual(out["effective_factor"], 0.2714 * 0.5, places=4)


if __name__ == "__main__":
    unittest.main()

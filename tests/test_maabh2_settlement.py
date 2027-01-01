import unittest

from scripts.maabh2_settlement import (
    DAILY_BATTLE_ENTRY,
    DAILY_REWARDS_ENTRY,
    SETTLEMENT_OVERRIDES,
)


class MaaBh2SettlementTests(unittest.TestCase):
    def test_gift_event_back_targets_arrow_and_preserves_card_order(self):
        nodes = SETTLEMENT_OVERRIDES[DAILY_BATTLE_ENTRY]
        entry = nodes["关卡选择链_备用_点活动返回"]["recognition"]
        original, gift = entry["param"]["any_of"]
        self.assertEqual(original["template"], ["huodongfanhui"])
        self.assertEqual(gift["all_of"][gift["box_index"]]["roi"], [46, 29, 65, 45])
        self.assertEqual([item["expected"] for item in gift["all_of"][:2]], [["好感度"], ["我的赠予"]])
        for index in range(1, 5):
            self.assertEqual(nodes[f"关卡选择链_备用_返回{index}"], {"recognition": entry})

    def test_last_fallback_returns_from_chapter_selection_before_finishing(self):
        nodes = SETTLEMENT_OVERRIDES[DAILY_BATTLE_ENTRY]
        self.assertTrue(nodes["结束"]["inverse"])
        home, tab, back = nodes["结束"]["next"]
        self.assertEqual(nodes[home]["recognition"]["param"]["any_of"], ["检测主界面_标志"])
        self.assertEqual(tab, "日常_回首页")
        self.assertEqual(back, "日常_点活动返回")
        [check] = nodes[back]["next"]
        self.assertIn(tab, nodes[check]["next"])
        self.assertNotIn("结束", SETTLEMENT_OVERRIDES[DAILY_REWARDS_ENTRY])

    def test_battle_only_retries_same_confirm_once_before_leaving_settlement(self):
        overrides = SETTLEMENT_OVERRIDES[DAILY_BATTLE_ENTRY]
        initial = overrides["日常_点确定"]
        retry_name, closed_name = initial["next"]
        retry = overrides[retry_name]
        closed = overrides[closed_name]

        self.assertEqual(retry["next"], [closed_name])
        [navigation_ready] = closed["next"]
        self.assertEqual(overrides[navigation_ready]["next"], ["日常_循环守卫"])
        self.assertEqual(initial["on_error"], [])
        self.assertEqual(retry["on_error"], [])
        self.assertEqual(initial["recognition"], retry["recognition"])
        title, button = initial["recognition"]["param"]["all_of"]
        self.assertEqual(title["expected"], [r"^战\s*斗\s*结\s*算$"])
        self.assertEqual(button["expected"], [r"^确\s*定$"])
        self.assertEqual(initial["recognition"]["param"]["box_index"], 1)
        self.assertEqual(initial["action"]["param"], {"target_offset": [0, 0, 0, 0]})
        self.assertTrue(closed["inverse"])

    def test_settlement_overrides_keep_battle_options_and_require_home_to_finish(self):
        overrides = SETTLEMENT_OVERRIDES[DAILY_BATTLE_ENTRY]
        for node in ("关卡选择链_判断bonus", "日常_开战", "日常_等确定", "日常_点切换"):
            self.assertNotIn(node, overrides)
        self.assertNotIn("timeout", overrides["日常_点确定"])

        for node in ("日常_点战斗回判断", "日常_点活动返回", "日常_回首页"):
            navigation = overrides[node]
            with self.subTest(node=node):
                [terminal_name] = navigation["on_error"]
                terminal = overrides[terminal_name]
                self.assertEqual(terminal["recognition"]["param"]["any_of"], ["检测主界面_标志"])
        self.assertTrue(overrides["日常_点战斗回判断"]["inverse"])
        [activity_nav] = overrides["日常_点活动返回"]["next"]
        self.assertTrue(overrides[activity_nav]["inverse"])
        self.assertNotIn("next", overrides["日常_回首页"])
        self.assertEqual(overrides["检测主界面"]["on_error"], [activity_nav])

    def test_rewards_recover_a_leftover_settlement_before_trying_home(self):
        overrides = SETTLEMENT_OVERRIDES[DAILY_REWARDS_ENTRY]
        recover_name, clear_name = overrides[DAILY_REWARDS_ENTRY]["next"]
        retry_name, _ = overrides[recover_name]["next"]
        self.assertEqual(overrides[retry_name]["next"], [clear_name])
        self.assertEqual(overrides[clear_name]["next"], ["每日_点首页"])
        self.assertTrue(overrides[clear_name]["inverse"])
        self.assertNotIn("每日_点任务", overrides)


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
IMAGES = Path(__file__).with_name("images")


class TestDotAbyssExplorationCampaign(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, exploration, numbers
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
        self.cv2, self.np = cv2, np
        self.common, self.exploration, self.numbers = common, exploration, numbers
        self.elapsed = 0.
        clock = SimpleNamespace(monotonic=lambda: self.elapsed, sleep=self.advance)
        patches = (
            patch.object(exploration, "time", clock),
            patch.multiple(common, monotonic=clock.monotonic, sleep=clock.sleep),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def advance(self, seconds):
        self.elapsed += seconds

    def place(self, frame, name, x, y):
        asset = self.common.template(name)
        height, width = asset.shape[:2]
        frame[y:y + height, x:x + width] = asset

    def frame(self, *templates):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        for name, x, y in templates:
            self.place(frame, name, x, y)
        return frame

    def bonus(self):
        return self.frame(("exploration_bonus_title", 473, 120), ("exploration_bonus_body", 460, 513),
                          ("common_claim_next", 565, 599))

    def quest_list(self, remaining, *, left):
        frame = self.frame(("exploration_list", 107, 23), ("common_back", 14, 12))
        if left:
            frame[650:655, 670:1070] = 180
            centers = (363, 722)
        else:
            frame[650:655, 870:1272] = 180
            centers = (363, 722, 1082)
        digit = self.numbers._number_glyphs()[str(remaining)].astype(self.np.uint8)
        glyph = self.cv2.resize(digit, (8, 11), interpolation=self.cv2.INTER_NEAREST_EXACT) > 0
        for index, center in enumerate(centers):
            self.place(frame, "exploration_reward_label", center + 119, 99)
            self.place(frame, "exploration_start", center - 25, 529)
            self.place(frame, "exploration_attempt_label", center - 58, 558)
            self.place(frame, "exploration_campaign_limit", center + 30, 559)
            frame[562:573, center + 15:center + 23][glyph] = 255
            if index:
                self.place(frame, "exploration_campaign_badge", center - 61, 346)
        return frame

    def test_first_notice_skips_exploration_without_pressing_it(self):
        team = self.frame(("exploration_team", 106, 24), ("exploration_entry", 993, 480))
        for popup in (self.bonus(), self.frame()):
            with self.subTest(known_bonus=self.np.any(popup)):
                device = Mock()
                device.screenshot.side_effect = lambda: popup if device.click.call_count else team
                ui = self.common.BattleUI(device)
                with patch.object(ui, "_overlay_button", side_effect=lambda frame: (10, 10, 4, 4) if frame is popup else None):
                    self.assertEqual(self.exploration.run(ui), "skipped")
                device.click.assert_called_once_with(1122, 494)
                device.swipe.assert_not_called()
                self.assertFalse(ui.submitted)

    def test_event_details_close_on_initial_entry_and_home_recovery(self):
        team = self.frame(("exploration_team", 106, 24), ("exploration_entry", 993, 480))
        details = self.frame(("exploration_list", 486, 56), ("exploration_detail_close", 1096, 51))
        quests = self.quest_list(3, left=True)
        for pages in ([details, team, quests], [team, details, quests]):
            with self.subTest(starts_on_details=pages[0] is details):
                device = Mock()
                device.screenshot.side_effect = lambda: pages[device.click.call_count]
                ui = self.common.BattleUI(device)
                self.assertEqual(ui._recovery_button(details), (1096, 51, 36, 36))
                self.assertIs(self.exploration._open_list(ui, initial=True), quests)
                expected = [call(1114, 69), call(1122, 494)]
                self.assertEqual(device.click.call_args_list, expected if pages[0] is details else expected[::-1])
                self.assertFalse(ui.submitted)

    def test_event_details_require_both_title_and_active_close_icon(self):
        ui = self.common.BattleUI(Mock())
        frame = self.frame(("exploration_detail_close", 1096, 51))
        self.assertIsNone(ui._overlay_button(frame))
        self.place(frame, "exploration_list", 486, 56)
        frame[51:87, 1096:1132] //= 3
        self.assertIsNone(ui._overlay_button(frame))

    def test_campaign_goes_to_the_right_after_each_clear_and_handles_bonus(self):
        lists = {(count, left): self.quest_list(count, left=left)
                 for count in range(4) for left in (True, False)}
        screen = lists[3, True]
        remaining = 3
        popup = self.bonus()
        device = Mock()
        device.screenshot.side_effect = lambda: screen

        def swipe(*args):
            nonlocal screen
            self.assertIs(screen, lists[remaining, True])
            self.assertEqual(args, (910, 300, 450, 300, 1050))
            screen = lists[remaining, False]

        def dismiss(x, y):
            nonlocal screen
            self.assertIs(screen, popup)
            self.assertEqual((x, y), (640, 690))
            screen = lists[remaining, True]

        def finish(_ui, start, *, campaign_count):
            nonlocal remaining, screen
            self.assertEqual(start, (1057, 529, 51, 24))
            self.assertEqual(campaign_count, remaining)
            self.assertIs(screen, lists[remaining, False])
            remaining -= 1
            screen = popup if remaining == 1 else lists[remaining, True]

        device.swipe.side_effect = swipe
        device.click.side_effect = dismiss
        ui = self.common.BattleUI(device)
        with patch.object(self.exploration, "_start_quest", side_effect=finish) as start:
            self.assertEqual(self.exploration.run(ui), "done")
        self.assertEqual([item.kwargs["campaign_count"] for item in start.call_args_list], [3, 2, 1])
        self.assertEqual(device.swipe.call_count, 3)
        device.click.assert_called_once_with(640, 690)

    def test_tagged_quest_can_fight_without_a_green_detail_reward(self):
        quest = self.quest_list(4, left=False)
        detail = self.frame(("exploration_detail", 560, 33), ("exploration_no_skip_cancel", 474, 634),
                            ("exploration_sortie", 716, 635))
        reward = self.frame(("common_claim_next", 565, 599))
        screens = [quest, detail, reward, self.quest_list(3, left=False)]
        device = Mock()
        device.screenshot.side_effect = lambda: screens[0]
        device.click.side_effect = lambda *_: screens.pop(0)
        ui = self.common.BattleUI(device)
        self.exploration._start_quest(ui, (1057, 529, 51, 24), campaign_count=4)
        self.assertEqual(device.click.call_args_list, [call(1082, 541), call(745, 649), call(2, 2)])

    def test_final_daily_attempt_with_slash_touching_limit(self):
        quest = self.frame(("exploration_list", 107, 23), ("exploration_reward_label", 1152, 99),
                           ("exploration_green_card", 1167, 123), ("exploration_start", 1008, 529))
        with self.np.load(IMAGES / "dotabyss_exploration_last_attempt.npz") as sample:
            quest[558:576, 975:1086] = sample["counter"]
        ui = self.common.BattleUI(Mock())
        for width in range(1275, 1286):
            with self.subTest(width=width):
                scene = self.cv2.resize(self.cv2.resize(quest, (width, 720)), (1280, 720))
                self.assertEqual(self.exploration._read_attempts(ui, scene, (975, 558, 63, 18)), (1, 3))

        empty = quest.copy()
        with self.np.load(IMAGES / "dotabyss_daily_counters.npz") as sample:
            empty[558:576, 1046:1058] = sample["zero"][:, 71:83]
        with patch.object(self.exploration, "_open_list", side_effect=[quest, empty]), \
                patch.object(self.exploration, "_start_quest") as start:
            self.assertEqual(self.exploration.run(ui), "done")
            start.assert_called_once_with(ui, (1008, 529, 51, 24))

        quest[558:576, 1046:1058] = 0
        with self.assertRaisesRegex(self.common.BattleError, "免费次数"):
            self.exploration._green_start(ui, quest)

    def test_native_zero_finishes_campaign_but_missing_digit_does_not(self):
        quest = self.quest_list(1, left=False)
        ui = self.common.BattleUI(Mock())
        with self.np.load(IMAGES / "dotabyss_daily_counters.npz") as sample:
            for x in (304, 664, 1024):
                quest[558:576, x:x + 113] = sample["zero"]
        self.assertTrue(self.exploration._campaign_spent(ui, quest, 1))
        self.assertEqual(self.exploration._find_campaign_quest(ui, quest), (None, (0, 6)))
        ui.device.click.assert_not_called()
        for x in (304, 664, 1024):
            quest[559:576, x + 71:x + 83] = 0
        self.assertFalse(self.exploration._campaign_spent(ui, quest, 1))

    def test_native_full_counter_reaches_the_rightmost_detail_and_skips(self):
        quest = self.quest_list(6, left=False)
        counter = self.cv2.imread(str(IMAGES / "dotabyss_campaign_attempts_full.png"))
        self.assertIsNotNone(counter)
        height, width = counter.shape[:2]
        quest[558:558 + height, 1024:1024 + width] = counter
        detail = self.frame(("exploration_detail", 560, 33), ("exploration_skip", 588, 635))
        prompt = self.frame(("exploration_skip_prompt", 495, 241), ("exploration_confirm_skip", 694, 488))
        screens = [quest, detail, prompt, self.quest_list(5, left=False)]
        device = Mock()
        device.screenshot.side_effect = lambda: screens[0]
        device.click.side_effect = lambda *_: screens.pop(0)
        ui = self.common.BattleUI(device)

        start, attempts = self.exploration._find_campaign_quest(ui, quest)
        self.assertEqual((start, attempts), ((1057, 529, 51, 24), (6, 6)))
        self.exploration._start_quest(ui, start, campaign_count=attempts[0])

        self.assertEqual(device.click.call_args_list, [call(1082, 541), call(640, 648), call(743, 501)])
        device.swipe.assert_not_called()

    def test_skip_accepts_bonus_then_a_decremented_list_without_a_reward_screen(self):
        quest = self.quest_list(4, left=False)
        detail = self.frame(("exploration_detail", 560, 33), ("exploration_skip", 588, 635))
        prompt = self.frame(("exploration_skip_prompt", 495, 241), ("exploration_confirm_skip", 694, 488))
        screens = [quest, detail, prompt, self.bonus(), self.quest_list(3, left=False)]
        device = Mock()
        device.screenshot.side_effect = lambda: screens[0]
        device.click.side_effect = lambda *_: screens.pop(0)
        ui = self.common.BattleUI(device)
        ui.task_popup_button = lambda frame: self.exploration._campaign_popup_button(ui, frame)
        self.exploration._start_quest(ui, (1057, 529, 51, 24), campaign_count=4)
        self.assertEqual(device.click.call_args_list, [
            call(1082, 541), call(640, 648), call(743, 501), call(640, 690),
        ])

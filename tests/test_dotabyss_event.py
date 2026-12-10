import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
IMAGES = Path(__file__).with_name("images")


class TestDotAbyssEvent(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, event, numbers
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
        self.cv2 = cv2
        self.np = np
        self.common = common
        self.event = event
        self.glyphs = numbers._number_glyphs()

    def frame(self, *marks):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        for name, x, y in marks:
            image = self.common.template(name)
            height, width = image.shape[:2]
            frame[y:y + height, x:x + width] = image
        return frame

    def test_carousel_starts_at_left_and_stops_after_first_supported_banner(self):
        quest = (
            ("common_adventures", 107, 21), ("event_carousel_previous", 544, 491),
            ("event_banner_period", 611, 560), ("event_banner_period", 918, 560),
            ("event_carousel_next", 1189, 491),
        )
        first = self.frame(*quest, ("event_page_active", 833, 588), ("event_page_idle", 860, 585))
        second = self.frame(*quest, ("event_page_idle", 830, 585), ("event_page_active", 863, 588))
        foreign = self.frame(("common_back", 14, 12))
        corridor = self.frame(("common_back", 14, 12), ("event_header", 108, 24),
                              ("event_stage_tab_active", 888, 88))
        # Returning from the rejected banner can reset the carousel to a different page.
        scenes = iter((
            (second, (564, 511)), (first, (564, 511)), (second, (1209, 511)),
            (first, (711, 503)), (foreign, (48, 36)),
            (second, (564, 511)), (first, (1018, 503)), (corridor, None),
        ))
        frame, expected = next(scenes)
        elapsed = 0

        def click(x, y):
            nonlocal frame, expected
            self.assertEqual((x, y), expected)
            frame, expected = next(scenes)

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = SimpleNamespace(screenshot=lambda: frame, click=click)
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep):
            self.assertIs(self.event._open_battle_event(self.common.BattleUI(device)), corridor)
        self.assertIsNone(expected)

    def test_forward_move_uses_active_page_even_if_idle_indicator_is_hidden(self):
        page = (("common_adventures", 107, 21), ("event_carousel_next", 1189, 491))
        first = self.frame(*page, ("event_page_active", 833, 588))
        second = self.frame(*page, ("event_page_active", 863, 588), ("event_banner_period", 611, 560))
        corridor = self.frame(("common_back", 14, 12), ("event_header", 108, 24),
                              ("event_stage_tab_active", 888, 88))
        scenes = iter(((first, (1209, 511)), (second, (711, 503)), (corridor, None)))
        frame, expected = next(scenes)
        elapsed = 0

        def click(x, y):
            nonlocal frame, expected
            self.assertEqual((x, y), expected)
            frame, expected = next(scenes)

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = SimpleNamespace(screenshot=lambda: frame, click=click)
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep):
            self.assertIs(self.event._open_battle_event(self.common.BattleUI(device)), corridor)
        self.assertIsNone(expected)

    def test_full_and_overflow_hud_read_exact_native_values(self):
        x, y, width, height = self.event.STAMINA
        for name, expected in (("full", 480), ("overflow", 960)):
            with self.subTest(name=name):
                crop = self.cv2.imread(str(IMAGES / f"dotabyss_event_stamina_{name}.png"))
                self.assertIsNotNone(crop)
                frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
                frame[y:y + height, x:x + width] = crop
                amount = self.event._stamina_amount(frame, self.event.STAMINA, fraction=True)
                self.assertEqual(amount, expected)

                # A readable numerator alone cannot authorize a stamina operation.
                frame[y:y + height, 499:x + width] = 0
                self.assertIsNone(self.event._stamina_amount(frame, self.event.STAMINA, fraction=True))

    def test_yellow_balances_still_require_stamina_icon_and_exact_deduction(self):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        ui = self.common.BattleUI(None)
        for template, (x, y) in (("event_detail_title", (561, 33)), ("event_detail_stamina", (834, 566))):
            mark = self.common.template(template)
            height, width = mark.shape[:2]
            frame[y:y + height, x:x + width] = mark

        def amount(region, text):
            x, y, width, height = region
            frame[y:y + height, x:x + width] = 0
            for index, digit in enumerate(text):
                left = x + 10 + 15 * index
                frame[y + 5:y + 21, left:left + 12] = self.glyphs[digit][..., None] * (0, 252, 241)

        before, after = self.event.DETAIL_BALANCES
        amount(before, "960")
        amount(after, "920")
        self.assertEqual(self.event._detail_balances(ui, frame, 40), (960, 920))
        amount(after, "930")
        self.assertIsNone(self.event._detail_balances(ui, frame, 40))
        amount(after, "920")
        frame[566:601, 834:871] = 0
        self.assertIsNone(self.event._detail_balances(ui, frame, 40))

    def test_story_sweep_checks_exact_maximum_and_spend_after_window_normalization(self):
        frame = self.cv2.imread(str(IMAGES / "dotabyss_story_event_sweep.png"))
        self.assertIsNotNone(frame)
        ui = self.common.BattleUI(None)
        for width in (1275, 1279, 1280, 1281, 1285):
            with self.subTest(width=width):
                resized = self.cv2.resize(frame, (width, 720))
                scene = self.cv2.resize(resized, (1280, 720))
                counts, balances = self.event._skip_spend(ui, scene, 40)
                self.assertEqual((counts, balances), ((14, 14), (585, 25)))
                self.assertIsNotNone(self.event.story_skip_confirm(ui, scene, self.event.SKIP_CONFIRM))
                self.assertIsNone(self.event._skip_spend(ui, scene, 41))

        x, y, width, height = self.event.SKIP_BALANCES[1]
        frame[y:y + height, x:x + width] = 0
        self.assertIsNone(self.event._skip_spend(ui, frame, 40))


if __name__ == "__main__":
    unittest.main()

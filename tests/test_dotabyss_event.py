import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
IMAGES = Path(__file__).with_name("images")


class TestDotAbyssEventStamina(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()

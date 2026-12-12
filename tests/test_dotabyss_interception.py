import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
MAP = Path(__file__).with_name("images") / "dotabyss_interception_changed_power.png"


class TestDotAbyssInterception(unittest.TestCase):
    def test_changed_power_does_not_hide_a_regular_target(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, interception
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise

        original = cv2.imread(str(MAP))
        self.assertIsNotNone(original)
        detail = np.zeros_like(original)
        heading = common.template("interception_details")
        height, width = heading.shape[:2]
        detail[137:137 + height, 650:650 + width] = heading
        target = interception.SLOTS[1]

        for width in (1275, 1280, 1285):
            with self.subTest(width=width):
                frame = cv2.resize(original, (width, 720))
                taps = []
                elapsed = 0

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def tap(x, y):
                    nonlocal frame
                    taps.append((x, y))
                    frame = detail

                ui = common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=tap))
                with (
                    patch.multiple(common, monotonic=lambda: elapsed, sleep=advance),
                    patch.multiple(interception, monotonic=lambda: elapsed, sleep=advance),
                ):
                    self.assertEqual(interception._available(ui, set()), (list(interception.SLOTS), None))
                    interception._open_detail(ui, target)

                self.assertEqual(len(taps), 1)
                x, y = taps[0]
                self.assertLessEqual(abs(x * 1280 / width - target[0]), 5)
                self.assertEqual(y, target[1] + 44)

        x, y = target
        original[y + 42:y + 95, x - 99:x + 87] = 0
        plus = common.template("interception_empty")
        height, width = plus.shape[:2]
        left, top = x - width // 2, y - height // 2
        original[top:top + height, left:left + width] = plus
        ui = common.BattleUI(SimpleNamespace(screenshot=lambda: original))
        with patch.multiple(interception, monotonic=lambda: elapsed, sleep=advance):
            self.assertEqual(interception._available(ui, set()), ([interception.SLOTS[0], interception.SLOTS[2]], None))


if __name__ == "__main__":
    unittest.main()

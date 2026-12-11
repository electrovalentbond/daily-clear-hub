import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
IMAGES = Path(__file__).with_name("images")


class TestCoveredEventCarousel(unittest.TestCase):
    def test_last_page_with_covered_indicator_can_advance(self):
        try:
            import cv2

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, event
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise

        frame = cv2.imread(str(IMAGES / "dotabyss_event_covered_page.png"))
        self.assertIsNotNone(frame)
        ui = common.BattleUI(None)
        self.assertIsNone(ui.find_bright("event_page_active", frame, region=event.CAROUSEL_DOTS))
        for width in (1275, 1280, 1285):
            with self.subTest(width=width):
                normalized = cv2.resize(cv2.resize(frame, (width, 720)), (1280, 720))
                self.assertEqual(event._active_page_x(ui, normalized), 929)
                self.assertTrue(all(event._dated_banner(ui, normalized, region, 929) is None
                                    for region in event.BANNER_DATES))

        first = frame.copy()
        first[575:625, 740:1030] = 0
        marker = common.template("event_page_active")
        height, width = marker.shape[:2]
        first[588:588 + height, 833:833 + width] = marker
        elapsed = 0
        taps = []

        def click(x, y):
            nonlocal frame
            taps.append((x, y))
            frame = first

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = SimpleNamespace(screenshot=lambda: frame, click=click)
        with patch.multiple(common, monotonic=lambda: elapsed, sleep=advance):
            result = event._carousel_move(common.BattleUI(device), 929, right=True)
        self.assertIs(result, first)
        self.assertEqual(event._active_page_x(ui, result), 841)
        self.assertEqual(taps, [(1208, 511)])


if __name__ == "__main__":
    unittest.main()

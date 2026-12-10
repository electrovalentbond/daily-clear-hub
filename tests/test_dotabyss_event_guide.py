import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
PAGE_X = (602, 632, 661)
NEXT_TAP = (1181, 335)
CLOSE_TAP = (640, 669)


class TestStoryEventGuide(unittest.TestCase):
    def setUp(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, event, event_guide
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise

        self.np = np
        self.common = common
        self.event = event
        self.guide = event_guide
        self.elapsed = 0
        clock = patch.multiple(common, monotonic=lambda: self.elapsed, sleep=self.advance)
        clock.start()
        self.addCleanup(clock.stop)

    def advance(self, seconds):
        self.elapsed += seconds

    def place(self, frame, name, x, y):
        mark = self.common.template(f"event_guide_{name}")
        height, width = mark.shape[:2]
        frame[y:y + height, x:x + width] = mark

    def page(self, *active):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        self.place(frame, "story_title", 108, 21)
        self.place(frame, "frame", 145, 51)
        for page in active:
            self.place(frame, "active_page", PAGE_X[page - 1], 622)
        if active == (3,):
            self.place(frame, "close", 567, 647)
        else:
            self.place(frame, "next", 1148, 303)
        return frame

    def run_event_guide(self, ui, arrived, *, timeout):
        def open_event(ui):
            ui.navigate(lambda _: None, arrived, description="剧情活动关卡", timeout=timeout)

        with patch.object(self.event, "_open_battle_event", side_effect=open_event):
            return self.event.run(ui)

    def test_progresses_through_three_pages_and_retries_an_ignored_arrow_click(self):
        first = self.page(1)
        second = self.page(2)
        last = self.page(3)
        ambiguous = self.page(1, 2)
        ready = self.np.zeros_like(first)
        pending = [(first, NEXT_TAP), (first, NEXT_TAP), (second, NEXT_TAP),
                   (last, CLOSE_TAP), (ready, None)]
        clicks = []

        def screenshot():
            return ambiguous if self.elapsed < 1.50 else pending[0][0]

        def click(x, y):
            self.assertGreaterEqual(self.elapsed, 1.50)
            _, expected = pending.pop(0)
            self.assertEqual((x, y), expected)
            clicks.append((self.elapsed, (x, y)))

        ui = self.common.BattleUI(SimpleNamespace(screenshot=screenshot, click=click))
        previous_popup = Mock(return_value=None)
        ui.task_popup_button = previous_popup

        self.assertEqual(self.run_event_guide(ui, lambda current: current is ready, timeout=14), "skipped")

        self.assertEqual(len(pending), 1)
        self.assertEqual([position for _, position in clicks], [NEXT_TAP, NEXT_TAP, NEXT_TAP, CLOSE_TAP])
        self.assertGreaterEqual(clicks[1][0] - clicks[0][0], self.common.CLICK_RETRY_SECONDS)
        self.assertIs(ui.task_popup_button, previous_popup)
        self.assertFalse(ui.submitted)

    def test_unverified_page_or_button_never_sends_an_input(self):
        middle_without_arrow = self.page(2)
        middle_without_arrow[303:367, 1148:1214] = 0
        self.place(middle_without_arrow, "close", 567, 647)
        unknown_story = self.page(1)
        unknown_story[21:53, 108:338] = 0
        for frame, page in ((self.page(), None), (self.page(1, 2), None),
                            (middle_without_arrow, 2), (unknown_story, None)):
            with self.subTest(page=page):
                self.elapsed = 0
                click = Mock()
                ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))

                self.assertEqual(self.guide.event_guide_page(ui, frame), page)
                with self.assertRaises(self.common.BattleError) as error:
                    self.run_event_guide(ui, lambda _: False, timeout=2)

                self.assertEqual(error.exception.status, "wrong_scene")
                click.assert_not_called()


if __name__ == "__main__":
    unittest.main()

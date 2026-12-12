import importlib.util
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np


class EventUIError(RuntimeError):
    pass


class Frame:
    def __init__(self, *labels, layout=None, dialogue=False, image=None):
        self.layout = layout
        self.dialogue = dialogue
        self.image = np.zeros((540, 960, 3), np.uint8) if image is None else image
        self.items = [SimpleNamespace(text=text, center=(x, y), score=1.)
                      for text, x, y in labels]

    def find(self, pattern, roi=(0, 0, 960, 540), exact=False):
        match = re.fullmatch if exact else re.search
        left, top, right, bottom = roi
        return next((item for item in self.items if left <= item.center[0] <= right
                     and top <= item.center[1] <= bottom and match(pattern, item.text)), None)

    def battle_dialogue(self):
        return False


def guide_image():
    # Build the same geometry as the guide without keeping the player's screenshot.
    image = np.full((540, 960, 3), 65, np.uint8)
    image[51:91, 33:74] = (240, 240, 240)
    image[57:84, 46:57] = (232, 130, 75)
    image[93:120, 18:91] = (25, 65, 210)
    arrow = np.array([(52, 136), (74, 166), (59, 166), (59, 199),
                      (45, 199), (45, 166), (30, 166)], dtype=np.int32)
    cv.fillPoly(image, [arrow], (70, 190, 255))
    return image


class RevivalPartNavigationTest(unittest.TestCase):
    def setUp(self):
        self.layout = SimpleNamespace(event_layout=lambda frame: frame.layout,
                                      map_dialogue=lambda frame: frame.dialogue,
                                      navigation_exit=Mock(return_value=None))

        class RevivalEventOnce:
            def entry_dialog(self, _screen):
                return False

        self.revival = RevivalEventOnce
        self.enterContext(patch.dict(sys.modules, {
            "pcrscript.game_ui": SimpleNamespace(event_layout=self.layout),
            "pcrscript.game_ui.screen": SimpleNamespace(EventUIError=EventUIError, normalized=lambda text: text),
            "pcrscript.run_session": SimpleNamespace(clock=SimpleNamespace(sleep=Mock())),
            "pcrscript.tasks.task_revival_event": SimpleNamespace(RevivalEventOnce=self.revival),
        }))
        path = Path(__file__).resolve().parents[1] / "core/pcr_revival_parts.py"
        spec = importlib.util.spec_from_file_location("_tested_pcr_revival_parts", path)
        self.parts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.parts)
        self.front = Frame(("去后篇", 50, 105), layout="map")
        self.back = Frame(("去前篇", 664, 109), layout="map")
        self.guide = Frame(("去后篇", 50, 105), layout="map", image=guide_image())

    def test_guide_is_recovered_without_switching_regular_hubs(self):
        self.parts.install_revival_navigation()
        self.assertIsNone(self.layout.navigation_exit(self.front))
        self.assertEqual(self.layout.navigation_exit(self.guide), (53, 75))
        self.assertEqual(self.layout.navigation_exit(Frame(dialogue=True)), (775, 495))
        self.assertIsNone(self.layout.navigation_exit(self.back))
        self.assertIsNone(self.layout.navigation_exit(Frame(dialogue=True)))

        runner = self.revival()
        runner.ui = Mock()
        self.assertTrue(runner.entry_dialog(self.guide))
        self.assertFalse(runner.entry_dialog(self.front))
        runner.ui.click.assert_called_once_with((53, 75))

    def test_switch_tracks_part_and_waits_for_verified_reverse_label(self):
        runner = SimpleNamespace(ui=Mock(), check_deadline=Mock(), entry_dialog=Mock(return_value=False),
                                 story_dialog=Mock(return_value=False))
        runner.ui.capture.side_effect = [self.front, Frame(dialogue=True), self.back]
        self.assertEqual(self.parts.current_part(self.front), "前篇")
        self.assertEqual(self.parts.current_part(self.back), "后篇")
        self.assertIs(self.parts.switch_part(runner, self.front, "后篇"), self.back)
        self.assertEqual(runner.ui.click.call_args_list, [call((50, 79)), call((775, 495))])

    def test_front_switch_recovers_the_reverse_label_with_focused_ocr(self):
        runner = SimpleNamespace(ui=Mock(), check_deadline=Mock(), entry_dialog=Mock(return_value=False),
                                 story_dialog=Mock(return_value=False))
        front = Frame(("超后_", 663, 111), layout="map")
        front.items[0].score = .55
        switch_on_map = Frame(("去后篇", 663, 106))
        left, right = self.parts.PART_SWITCH_REGIONS
        runner.ui.capture.return_value = front
        runner.ui.read_region.side_effect = [Frame(), switch_on_map]
        self.assertIs(self.parts.switch_part(runner, self.back, "前篇"), front)
        runner.ui.click.assert_called_once_with((664, 83))
        self.assertEqual(runner.ui.read_region.call_args_list,
                         [call(front, left, classify=False), call(front, right, classify=False)])

    def test_wrong_layout_or_visible_modal_never_switches(self):
        runner = SimpleNamespace(ui=Mock())
        runner.ui.read_region.side_effect = lambda screen, *_args, **_kwargs: screen
        outside_map = Frame(("去前篇", 664, 109), layout="list")
        visible_modal = Frame(("去前篇", 664, 109), ("首领详情", 445, 28), layout="map")
        for screen in (outside_map, visible_modal, Frame(("去前篇", 464, 109), layout="map")):
            self.assertIsNone(self.parts.current_part(screen))
            with self.assertRaises(EventUIError):
                self.parts.switch_part(runner, screen, "前篇")
        self.assertTrue(all(args[0] not in (outside_map, visible_modal)
                            for args, _ in runner.ui.read_region.call_args_list))
        runner.ui.click.assert_not_called()

    def test_gold_arrow_alone_cannot_click_an_unrelated_screen(self):
        image = guide_image()
        image[:128] = 65
        self.assertIsNone(self.parts.guided_switch(Frame(image=image)))

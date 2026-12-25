import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"


class TestCharacterGifts(unittest.TestCase):
    def setUp(self):
        try:
            import numpy as np
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, character_gifts
        except ImportError as exc:
            self.skipTest(f"Screenshot dependencies unavailable: {exc.name}")
        self.gifts = character_gifts
        self.common = common
        self.ui = common.BattleUI(None)
        self.np = np

    def scene(self, shade, *marks):
        frame = self.np.full((720, 1280, 3), shade, dtype=self.np.uint8)
        for name, x, y in marks:
            tile = self.common.template(name)
            h, w = tile.shape[:2]
            frame[y:y+h, x:x+w] = tile
        return frame

    def test_ignore_hud_and_require_reward_and_next(self):
        frame = self.scene(0, ("common_home_active", 97, 640), ("character_gift", 1175, 510),
                           ("character_gift", 62, 490), ("character_gift", 1010, 130))
        self.assertTrue(self.ui.home_visible(frame))
        self.assertIsNone(self.gifts._gift(self.ui, frame))
        self.assertFalse(self.gifts._reward(self.ui, self.scene(0, ("common_claim_next", 565, 504))))
        self.assertFalse(self.gifts._reward(self.ui, self.scene(0, ("character_reward", 534, 185))))

    def scan(self, gifts):
        ui, task = self.ui, self.gifts
        pos = (1, 1)
        visited = set()
        clicks = []
        receipt = self.scene(0, ("character_reward", 534, 185), ("common_claim_next", 565, 504))

        def read():
            visited.add(pos)
            marks = [("character_gift", x, y) for x, y in gifts.get(pos, [])]
            return self.scene(0, ("common_home_active", 97, 640), *marks)

        def swipe(*direction, duration):
            nonlocal pos
            if direction == task.ALIGN:
                pos = (0, 3)
                return
            if direction == task.CENTER:
                pos = (1, 1)
                return
            x, y = pos
            dx, dy = {task.SE: (-1, 0), task.NW: (1, 0),
                      task.SW: (0, -1), task.NE: (0, 1)}[direction]
            pos = (max(0, min(3, x + dx)), max(0, min(3, y + dy)))

        def navigate(button, arrived, *, submit=False, **kwargs):
            if submit:
                x, y, _, _ = button(read())
                gifts[pos].remove((x, y))
                clicks.append((x, y))
                frame = receipt
            else:
                self.assertEqual(button(receipt), self.common.REWARD_TAP)
                frame = read()
            self.assertTrue(arrived(frame))
            return frame

        ui.read_scene, ui.swipe, ui.navigate, ui.home = read, swipe, navigate, Mock()
        with patch.object(task, "sleep"):
            result = task.run(ui)
        self.assertEqual(len(visited), 16)
        self.assertEqual(pos, (1, 1))
        return result, clicks

    def test_collect_multiple_and_offscreen(self):
        result, clicks = self.scan({(1, 1): [(401, 293), (743, 54)], (2, 2): [(802, 520)]})
        self.assertEqual(result, "done")
        self.assertCountEqual(clicks, [(401, 293), (743, 54), (802, 520)])

    def test_empty_map_skips_without_clicks(self):
        self.assertEqual(self.scan({}), ("skipped", []))

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"


class TestMainStory(unittest.TestCase):
    def setUp(self):
        try:
            import numpy as np
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, main_story
        except ImportError as exc:
            self.skipTest(f"Screenshot dependencies unavailable: {exc.name}")
        self.story = main_story
        self.ui = common.BattleUI(None)
        self.np = np
        self.template = common.template
        with np.load(Path(__file__).with_name("images") / "dotabyss_main_story.npz") as data:
            self.regions = dict(data)

    def scene(self, name, *marks):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        for key, image in self.regions.items():
            scene, x, y = key.split("_")
            if scene == name:
                self.put(frame, image, int(x), int(y))
        for key, x, y in marks:
            self.put(frame, self.template(key), x, y)
        return frame

    @staticmethod
    def put(frame, image, x, y):
        h, w = image.shape[:2]
        frame[y:y + h, x:x + w] = image

    def test_native_balances_and_maximum(self):
        frame = self.scene("detail", ("main_detail", 235, 119), ("event_detail_title", 561, 33),
                           ("event_detail_stamina", 834, 565))
        self.assertEqual(self.story._balances(self.ui, frame, 40), (480, 440))
        self.assertIsNone(self.story._balances(self.ui, frame, 30))
        self.assertEqual(self.story._stamina(self.scene("map")), 480)
        self.assertEqual(self.story._stamina(self.scene("low")), 40)
        event = self.story.event
        for name, counts in [("skip", (1, 12)), ("single", (1, 1))]:
            frame = self.scene(name, ("event_skip_stamina", 391, 84))
            self.assertEqual(event._skip_counts(self.ui, frame), counts)
            spend = event._skip_spend(self.ui, frame, 40)
            self.assertEqual(spend, None if name == "skip" else ((1, 1), (44, 4)))

    def test_pending_then_interrupted_then_last_sweep(self):
        chapter = self.scene("", ("main_list", 109, 22), ("main_very_hard", 51, 362),
                             ("main_nine", 263, 345), ("main_challenge", 1101, 340))
        marks = (("main_map", 75, 48), ("main_second", 356, 177), ("main_close", 1191, 65))
        pending = self.scene("map", *marks, ("main_bonus_active", 26, 588))
        self.assertEqual(self.ui._recovery_button(pending), (1191, 65, 47, 37))
        boss = self.scene("", ("main_bonus_title", 510, 31), ("event_detail_skip", 549, 628))
        free = self.scene("", ("main_bonus_confirm", 491, 199), ("event_skip_confirm", 654, 522))
        reward = self.scene("", ("common_claim_next", 565, 659))
        popup = self.scene("", ("main_bonus_popup", 436, 175), ("main_bonus_go", 657, 508))
        detail = self.scene("", ("event_detail_title", 561, 33), ("main_detail", 235, 119))
        full, last = self.scene("map", *marks), self.scene("low", *marks)
        empty = last.copy()
        empty[66:94, 1058:1074] = 0  # Remove the leading 4 in 40/480.
        self.assertEqual(self.story._stamina(empty), 0)
        frames = iter([pending, boss, free, reward, full, detail, reward, popup,
                       boss, free, reward, last, detail, reward, empty, chapter])
        current = next(frames)
        actions = []

        def navigate(button, arrived, **options):
            nonlocal current
            if not arrived(current):
                box = button(current)
                self.assertTrue(box, options["description"])
                x, y, w, h = box
                actions.append((x + w // 2, y + h // 2))
                current = next(frames)
            self.assertTrue(arrived(current), options["description"])
            return current

        def sweep(ui, cost, **kwargs):
            nonlocal current
            self.assertIs(current, detail)
            actions.append(cost)
            current = next(frames)

        self.ui.read_scene = lambda: current
        self.ui.navigate = navigate
        with patch.object(self.story.event, "_sweep_stage", sweep):
            self.assertEqual(self.story.run(self.ui), "done")
        self.assertIs(current, chapter)
        self.assertEqual([a for a in actions if a in ((105, 550), (743, 541), 40)],
                         [(105, 550), (743, 541), 40, (743, 541), 40])
        self.assertIn((743, 526), actions)

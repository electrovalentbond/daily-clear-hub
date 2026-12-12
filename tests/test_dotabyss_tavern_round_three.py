import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
PREVIEW = Path(__file__).with_name("images") / "dotabyss_tavern_round_three_preview.png"


class TestTavernRoundThree(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, tavern, tavern_board
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise
        self.common, self.tavern, self.board = common, tavern, tavern_board
        self.cv2, self.np = cv2, np
        self.preview = cv2.imread(str(PREVIEW))
        self.assertIsNotNone(self.preview)

    def test_native_preview_recognizes_selected_drink_card_and_clicks_next(self):
        # The native fixture retains the highlighted room borders and dimmed buff icons.
        for width, tap_x in ((1275, 1174), (1280, 1179), (1285, 1184)):
            with self.subTest(width=width):
                self.check_preview_transition(width, tap_x)

    def check_preview_transition(self, width, tap_x):
        frame = self.cv2.resize(self.preview, (width, 720))
        elapsed, clicks = 0, []
        skills_frame = self.np.zeros_like(self.preview)
        skills = None

        def read_board(ui, frame):
            return skills if frame is skills_frame else self.board.read_board(ui, frame)

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def click(x, y):
            nonlocal frame
            clicks.append((x, y))
            frame = skills_frame

        ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
        with (
            patch.multiple(self.common, monotonic=lambda: elapsed, sleep=advance),
            patch.object(self.tavern, "read_board", read_board),
        ):
            preview = self.tavern._open_board(ui, restarted=False)
            self.assertEqual((preview.turn, preview.phase, preview.selected), (3, "preview", 2))
            self.assertEqual([(card.category, card.percent, card.floor) for card in preview.cards],
                             [("service", 80, None), ("drink", 80, None), ("drink", 10, 1)])
            self.assertEqual(preview.preview_targets, frozenset({6, 7, 8}))
            self.assertEqual(preview.cells, (frozenset({"food", "service", "drink"}),) * 9)
            skills = replace(preview, phase="skills", available=frozenset({6, 7, 8}))
            self.assertEqual(self.tavern._confirm_card(ui, preview), (skills, 10))

        self.assertEqual(clicks, [(tap_x, 648)])

    def test_round_three_all_buffed_selects_an_eighty_percent_card(self):
        # Use the native cards and HUD to reconstruct the arrow and Next changes across a selection.
        cards = self.preview.copy()
        cards[534:565, 827:874] = self.preview[550:581, 406:453]
        cards[621:679, 1108:1253] = 0
        preview = cards.copy()
        preview[545:584, 401:458] = 0
        preview[621:679, 1108:1253] = self.preview[621:679, 1108:1253]
        frame, elapsed = cards, 0
        clicks = []

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def click(x, y):
            nonlocal frame
            clicks.append((x, y))
            frame = preview

        ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
        initial = self.board.read_board(ui, cards)
        self.assertIsNotNone(initial)
        self.assertEqual((initial.turn, initial.phase), (3, "cards"))
        self.assertEqual(initial.cells, (frozenset({"food", "service", "drink"}),) * 9)
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=advance):
            selected = self.tavern._pick_card(ui, initial)

        self.assertEqual((selected.phase, selected.selected, selected.cards[selected.selected].percent),
                         ("preview", 0, 80))
        self.assertEqual(clicks, [(433, 645)])

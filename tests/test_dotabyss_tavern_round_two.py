import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
PREVIEW = Path(__file__).with_name("images") / "dotabyss_tavern_round_two_preview.png"


class TestTavernRoundTwo(unittest.TestCase):
    def test_raised_right_card_tilted_one(self):
        try:
            import numpy as np
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import tavern_board
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        rows = ([".###.....", "#########", "#########", "########.", "..######."]
                + ["...#####."] * 5 + ["..######."] * 5 + ["..#####.."] * 6)
        mask = np.array([list(row) for row in rows]) == "#"
        self.assertLessEqual(tavern_board._glyph_distance(mask, "1"), .25)
        self.assertGreater(tavern_board._glyph_distance(mask, "8"), .23)

    def test_preview_tint_on_empty_buff_slots_does_not_block_next(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, tavern, tavern_board
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise

        native = cv2.imread(str(PREVIEW))
        self.assertIsNotNone(native)
        # Reconstruct the unselected stage from the original markers and the middle arrow.
        cards = native.copy()
        cards[533:564, 409:456] = native[533:564, 618:665]
        cards[621:679, 1108:1253] = 0
        before_with_ambiguous_buffs = cards.copy()
        for x in tavern_board.ROOM_COLUMNS:
            cards[176:190, x + 17:x + 107] = native[31:45, x + 17:x + 107]
            cards[202:228, x + 127:x + 279] = native[57:83, x + 127:x + 279]

        service = frozenset({"service"})
        buffed = frozenset({"food", "service"})
        rooms = (service,) * 3 + (buffed,) * 3 + (service,) * 3
        skill_frame = np.zeros_like(native)

        for width, tap_card, tap_next in ((1275, 431, 1174), (1280, 433, 1179), (1285, 435, 1184)):
            with self.subTest(width=width):
                preview_frame = cv2.resize(native, (width, 720))
                frame = cv2.resize(cards, (width, 720))
                elapsed, clicks = 0, []
                skills = None

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def click(x, y):
                    nonlocal frame
                    clicks.append((x, y))
                    frame = preview_frame if len(clicks) == 1 else skill_frame

                def read_board(ui, image):
                    return skills if image is skill_frame else tavern_board.read_board(ui, image)

                ui = common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
                with (
                    patch.multiple(common, monotonic=lambda: elapsed, sleep=advance),
                    patch.object(tavern, "read_board", read_board),
                ):
                    initial = tavern._open_board(ui, restarted=False)
                    self.assertEqual((initial.turn, initial.phase, initial.cells), (2, "cards", (service,) * 9))
                    preview = tavern._pick_card(ui, initial)
                    self.assertEqual((preview.turn, preview.phase, preview.selected), (2, "preview", 0))
                    self.assertEqual((preview.cards[0].category, preview.cards[0].percent, preview.cards[0].floor),
                                     ("food", 10, 2))
                    self.assertEqual(preview.preview_targets, frozenset({3, 4, 5}))
                    self.assertIsNone(preview.cells)
                    skills = tavern_board.Board(2, "skills", preview.cards, rooms, 0,
                                                available=frozenset({8}))
                    self.assertEqual(tavern._confirm_card(ui, preview), (skills, 10))

                self.assertEqual(clicks, [(tap_card, 645), (tap_next, 648)])

        ui = common.BattleUI(None)
        unselected_unreadable = native.copy()
        unselected_unreadable[566:620, 593:691] = 0
        self.assertEqual(tavern_board.read_board(ui, unselected_unreadable).selected, 0)

        selected_unreadable = native.copy()
        selected_unreadable[566:620, 382:481] = 0
        self.assertIsNone(tavern_board.read_board(ui, selected_unreadable))

        # With all arrows present and Next absent, the same tint still leaves the buff state unverified.
        self.assertEqual(tavern_board.read_phase(ui, before_with_ambiguous_buffs), "cards")
        self.assertIsNone(tavern_board.read_board(ui, before_with_ambiguous_buffs))

import sys
import unittest
from itertools import cycle, product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
IMAGES = Path(__file__).with_name("images")
FULL = frozenset({"food", "drink", "service"})
SERVICE = frozenset({"service"})
MISSING_FOOD = frozenset({"drink", "service"})


class TestTavernFlow(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, tavern, tavern_board, tavern_policy, tavern_scenes
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise
        self.common = common
        self.cv2, self.np = cv2, np
        self.tavern = tavern
        self.policy = tavern_policy
        self.scenes = tavern_scenes
        self.Card = tavern_board.Card
        self.board = tavern_board
        self.Board = tavern_board.Board

    def test_twenty_percent_floor_card_is_read_and_preferred_to_single_targets(self):
        b = self.board
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        frame[570:620, 590:690] = (130, 130, 40)
        for i, glyph in enumerate("+20%"):
            x = 605 + 17 * i
            frame[580:596, x:x + 12][b._percent_glyphs()[glyph] > .5] = (0, 220, 0)
        with patch.object(b, "_card_floor", return_value=1):
            card = b._read_card(frame, 642, False)
        self.assertEqual((card.category, card.percent, card.targets), ("drink", 20, {6, 7, 8}))
        single = b.Card("drink", 80, (0, 0, 1, 1))
        self.assertEqual(self.policy.choose_card(1, (single, card, single), (frozenset(),) * 9), 1)

    def test_narrow_proposals_survive_flip_but_not_stray_pink_lines(self):
        board = self.board
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        pink = (90, 0, 240)
        for x, y in board.ROOMS:
            # Mid-flip label width is 36 px, with only 17-28 pink pixels per row.
            frame[y + 39:y + 57, x + 24:x + 60] = pink
            frame[y + 39:y + 57, x + 36:x + 48] = 0
        self.assertEqual(board._skills(frame), (frozenset(range(9)), None))
        x, y = board.ROOMS[6]
        frame[y:y + 75, x:x + 80] = 0
        frame[y + 40:y + 44, x + 10:x + 75] = pink
        self.assertIsNone(board._proposal(frame, 6))
        frame[y:y + 75, x:x + 80] = 0
        frame[y + 18:y + 62, x + 35:x + 49] = pink
        self.assertIsNone(board._proposal(frame, 6))

    def test_first_turn_waits_without_clicking_until_left_bottom_is_ready(self):
        cards = self.offers(("drink", 80), ("drink", 80), ("food", 80))
        cells = (frozenset(),) * 9
        missing = self.Board(1, "skills", cards, cells, 0, available=frozenset({3, 7, 8}))
        ready = self.Board(1, "skills", cards, cells, 0, available=frozenset(range(9)))
        selected = self.Board(1, "skills", cards, cells, 0, selected_skill=6)
        following = self.Board(2, "cards", cards, cells)
        taps = []
        clock = 0

        def advance(seconds):
            nonlocal clock
            clock += seconds

        def screenshot():
            if clock < 1:
                self.assertFalse(taps)
                return missing
            return (ready, selected, following)[len(taps)]

        ui = self.common.BattleUI(SimpleNamespace(screenshot=screenshot, click=lambda x, y: taps.append((x, y))))
        ui.close_overlays = lambda _: False
        with (
            patch.multiple(self.common, monotonic=lambda: clock, sleep=advance),
            patch.multiple(self.tavern, read_board=lambda ui, frame: frame,
                           read_turn=lambda ui, frame: frame.turn, read_phase=lambda ui, frame: frame.phase,
                           skill_button=lambda ui, frame, index: (220 + index * 50, 100, 8, 8),
                           decide_button=lambda ui, frame: (1180, 640, 8, 8)),
        ):
            self.assertIs(self.tavern._pick_skill(ui, missing, 80), following)
        self.assertEqual(taps, [(524, 104), (1184, 644)])

    def test_raised_proposals_cover_the_left_border_of_highlighted_rooms(self):
        board = self.board
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        pink = (90, 0, 240)
        for index, (x, y) in enumerate(board.ROOMS):
            frame[y:y + 4, x:x + 294] = pink
            if index != 6:
                frame[y - 2:y + 38, x + 10:x + 74] = 240
                frame[y + 44:y + 58, x + 10:x + 74] = pink
            frame[y + 24:y + 44, x + 130:x + 154] = 252
            if index in (3, 4, 5):
                frame[y + 24:y + 44, x + 190:x + 214] = 252
                frame[y + 24:y + 44, x + 250:x + 274] = (5, 0, 49)
        cards = self.offers(("food", 5), ("food", 10), ("food", 5))
        food = frozenset({"food"})
        middle = frozenset({"food", "service"})
        with (
            patch.object(board, "read_turn", return_value=2),
            patch.object(board, "_phase", return_value=("skills", 0)),
            patch.object(board, "_read_card", side_effect=cycle(cards)),
        ):
            state = board.read_board(None, frame)
            self.assertEqual(state.cells, (food,) * 3 + (middle,) * 3 + (food,) * 3)
            self.assertEqual(state.available, frozenset(range(9)) - {6})
            self.assertEqual(self.policy.choose_skill(2, 5, state.cells, state.available), 5)
            # Without an outline the tinted slot is still ambiguous.
            x, y = board.ROOMS[3]
            frame[y - 2:y + 6, x:x + 294] = 0
            self.assertIsNone(board.read_board(None, frame))

    def test_staff_highlight_tints_empty_slots_but_does_not_restore_spent_proposals(self):
        board = self.board
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        for index, (x, y) in enumerate(board.ROOMS):
            frame[y:y + 4, x:x + 120] = (90, 0, 240)
            frame[y + 24:y + 44, x + 130:x + 154] = 252
            frame[y + 24:y + 44, x + 190:x + 214] = 252
            if index != 6:
                frame[y + 44:y + 54, x + 10:x + 65] = (90, 0, 240)
        cards = self.offers(("food", 80), ("food", 5), ("food", 80))
        for turn, tint in enumerate(((13, 0, 82), (12, 0, 81), (0, 64, 80), (75, 75, 0), (12, 0, 85)), 1):
            for x, y in board.ROOMS:
                frame[y + 24:y + 44, x + 250:x + 274] = tint
            with (
                self.subTest(turn=turn),
                patch.object(board, "read_turn", return_value=turn),
                patch.object(board, "_phase", return_value=("skills", 1)),
                patch.object(board, "_read_card", side_effect=cycle((None, cards[1], None))),
            ):
                state = board.read_board(None, frame)
                self.assertEqual(state.cells, (frozenset({"food", "service"}),) * 9)
                self.assertEqual(state.available, frozenset(range(9)) - {6})
                self.assertIsNone(board.skill_button(None, frame, 6))
                self.assertIsNone(board._read_cells(frame))
                frame[60:80, 440:464] = 85  # An ambiguous grey slot is not a tinted empty slot.
                self.assertIsNone(board.read_board(None, frame))

    def offers(self, *cards):
        return tuple(self.Card(category, percent, (100 + 100 * index, 620, 8, 8))
                     for index, (category, percent) in enumerate(cards))

    def free_entry(self):
        frame = self.cv2.imread(str(IMAGES / "dotabyss_tavern_free_entry.png"))
        self.assertIsNotNone(frame)
        return frame

    def confirmation_frame(self, name, background):
        crop = self.cv2.imread(str(IMAGES / f"dotabyss_tavern_{name}_confirmation.png"))
        self.assertIsNotNone(crop)
        frame = background.copy()
        height, width = crop.shape[:2]
        frame[185:185 + height, 334:334 + width] = crop
        return frame

    def campaign_screens(self):
        room = self.free_entry()
        offer, confirm, result = (self.np.zeros_like(room) for _ in range(3))

        def place(frame, name, x, y):
            label = self.common.template(name)
            h, w = label.shape[:2]
            frame[y:y+h, x:x+w] = label

        place(offer, "tavern_scene_free_confirm_title", 608, 201)
        place(confirm, "tavern_scene_free_confirm_title", 608, 132)
        place(result, "tavern_scene_settlement", 764, 68)
        place(result, "tavern_scene_next", 1167, 636)
        offer[456:504, 550:713] = 255
        confirm[526:574, 650:836] = (0, 200, 252)
        with self.np.load(self.common.IMAGES / "tavern_campaign.npz") as labels:
            for frame, name, x, y in (
                (offer, "offer", 461, 316), (offer, "one_left", 516, 359), (offer, "skip", 584, 465),
                (confirm, "campaign", 495, 334), (confirm, "count", 660, 386), (confirm, "confirm", 696, 533),
            ):
                h, w = labels[name].shape
                frame[y:y+h, x:x+w, 1] = labels[name]
        return [result, offer, confirm, result, room]

    def test_bonus_operation_resumes_at_either_dialog_and_finishes_with_next(self):
        expected = [(1201, 654), (631, 480), (743, 550), (1201, 654)]
        for start in (0, 1, 2):
            frames = self.campaign_screens()[start:]
            clicks = []
            elapsed = 0

            def sleep(seconds):
                nonlocal elapsed
                elapsed += seconds

            device = SimpleNamespace(screenshot=lambda: frames[len(clicks)],
                                     click=lambda x, y: clicks.append((x, y)))
            with self.subTest(start=start), patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep):
                ui = self.common.BattleUI(device)
                self.assertEqual(self.tavern.run(ui, None), "done")
                self.assertEqual(clicks, expected[start:])

    def test_bonus_skip_requires_free_campaign_count_and_live_button(self):
        ui = self.common.BattleUI(None)
        _, offer, confirm, _, _ = self.campaign_screens()
        offer[359:385, 516:753] = 0
        self.assertFalse(self.scenes.campaign_offer(ui, offer))
        for region in ((334, 357, 495, 781), (386, 410, 660, 708), (526, 574, 650, 836)):
            top, bottom, left, right = region
            invalid = confirm.copy()
            invalid[top:bottom, left:right] = 0
            self.assertFalse(self.scenes.campaign_confirmation(ui, invalid))

    def test_free_entry_accepts_the_narrower_native_opening_label(self):
        frame = self.free_entry()
        ui = self.common.BattleUI(None)
        box = self.scenes.start_button(ui, frame)
        self.assertIsNotNone(box)
        x, y, width, height = box
        self.assertTrue(1110 <= x + width // 2 <= 1220)
        self.assertTrue(245 <= y + height // 2 <= 305)
        self.assertIsNone(self.scenes.start_button(ui, frame // 2))

    def test_free_open_retries_only_the_verified_confirmation_and_reaches_turn_one(self):
        room = self.free_entry()
        confirmation = self.confirmation_frame("free", room // 2)
        first_turn = self.np.zeros_like(room)
        board = self.Board(1, "cards", self.offers(("food", 5)), (frozenset(),) * 9)
        opening_tap = (1164, 280)
        confirm_tap = (743, 479)

        for initial, taps in (
            (room, [opening_tap, confirm_tap, confirm_tap]),
            (confirmation, [confirm_tap, confirm_tap]),
        ):
            with self.subTest(resume_on_confirmation=initial is confirmation):
                frame, elapsed = initial, 0
                clicks = []

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def click(x, y):
                    nonlocal frame
                    index = len(clicks)
                    self.assertEqual((x, y), taps[index])
                    clicks.append(elapsed)
                    # The first confirmation click is ignored by the game.
                    frame = first_turn if len(clicks) == len(taps) else confirmation

                ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
                with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=advance), patch.multiple(
                    self.tavern, read_turn=lambda _ui, frame: 1 if frame is first_turn else None,
                    read_board=lambda _ui, frame: board if frame is first_turn else None,
                ):
                    self.assertIs(self.tavern._open_board(ui, restarted=False), board)

                self.assertIs(frame, first_turn)
                self.assertEqual(len(clicks), len(taps))
                self.assertGreaterEqual(clicks[-1] - clicks[-2], self.common.SUBMIT_RETRY_SECONDS)

    def test_tinted_confirmation_with_moving_caption_keeps_a_stable_tap(self):
        room = self.free_entry()
        confirmation = self.confirmation_frame("free", room // 2)
        x, y, width, height = 688, 461, 111, 36
        caption = confirmation[y:y + height, x:x + width]
        blue, green, red = self.np.moveaxis(caption, -1, 0)
        fill = (blue < 90) & (green >= 150) & (red >= 225)
        variants = []
        for offset, color in ((3, (0, 185, 245)), (-3, (5, 217, 252)), (0, (25, 168, 235))):
            variant = confirmation.copy()
            variant[y:y + height, x - 5:x + width + 5] = color
            moved = caption.copy()
            moved[fill] = color
            variant[y:y + height, x + offset:x + offset + width] = moved
            variants.append(variant)

        first_turn = self.np.zeros_like(room)
        frames = cycle(variants)
        elapsed = 0
        clicks = []

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def screenshot():
            if not clicks:
                return room
            if len(clicks) < 3:
                return next(frames)
            return first_turn

        def click(x, y):
            clicks.append((x, y))

        ui = self.common.BattleUI(SimpleNamespace(screenshot=screenshot, click=click))
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=advance):
            result = self.scenes.start_tavern(ui, lambda frame: frame is first_turn)

        self.assertIs(result, first_turn)
        self.assertEqual(clicks, [(1164, 280), (743, 479), (743, 479)])

    def test_native_narrow_confirmation_opens_the_first_turn_once(self):
        room = self.free_entry()
        confirmation = self.confirmation_frame("free", room // 2)
        fixture = self.cv2.imread(str(IMAGES / "dotabyss_tavern_native_start.png"))
        self.assertIsNotNone(fixture)
        # The sparse fixture keeps actual modal regions and first-turn HUD/card regions in place.
        first_turn = fixture.copy()
        for y, height, x, width in ((191, 55, 591, 98), (318, 59, 460, 357), (449, 63, 645, 208)):
            area = (slice(y, y + height), slice(x, x + width))
            confirmation[area] = fixture[area]
            first_turn[area] = 0

        for start, taps in ((room, [(1164, 280), (743, 479)]), (confirmation, [(743, 479)])):
            with self.subTest(resume_on_confirmation=start is confirmation):
                frame, elapsed = start, 0
                clicks = []

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def click(x, y):
                    nonlocal frame
                    clicks.append((x, y))
                    self.assertEqual(clicks, taps[:len(clicks)])
                    frame = first_turn if len(clicks) == len(taps) else confirmation

                ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
                self.assertTrue(self.scenes.free_confirmation_visible(ui, confirmation))
                with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=advance):
                    board = self.tavern._open_board(ui, restarted=False)

                self.assertEqual(clicks, taps)
                self.assertEqual((board.turn, board.phase), (1, "cards"))
                self.assertEqual([card.percent for card in board.cards], [10, 10, 5])

    def test_free_confirmation_requires_both_the_live_gold_button_and_its_label(self):
        room = self.free_entry()
        confirmation = self.confirmation_frame("free", room // 2)
        disabled = confirmation.copy()
        disabled[454:506, 647:842] //= 2
        wrong_caption = confirmation.copy()
        wrong_caption[461:497, 688:799] = (0, 201, 252)
        exit_caption = self.common.template("tavern_exit_confirm")
        height, width = exit_caption.shape[:2]
        wrong_caption[457:457 + height, 711:711 + width] = exit_caption
        ui = self.common.BattleUI(None)

        for name, frame in (("disabled button", disabled), ("exit label", wrong_caption)):
            with self.subTest(name=name):
                self.assertTrue(self.scenes.free_confirmation_visible(ui, frame))
                self.assertIsNone(self.scenes.free_confirmation_button(ui, frame))

    def test_replay_and_game_exit_cannot_confirm_a_free_tavern_game(self):
        room = self.free_entry()
        replay = room.copy()
        for name, x, y in (("tavern_scene_replay_done", 468, 173), ("tavern_scene_replay_cost", 366, 295)):
            asset = self.common.template(name)
            height, width = asset.shape[:2]
            replay[y:y + height, x:x + width] = asset
        exit_dialog = self.confirmation_frame("exit", room)

        for dialog in (replay, exit_dialog):
            with self.subTest(paid_replay=dialog is replay):
                frame, elapsed = room, 0
                clicks = []

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def click(x, y):
                    nonlocal frame
                    clicks.append((x, y))
                    frame = dialog

                ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
                self.assertFalse(self.scenes.free_confirmation_visible(ui, dialog))
                self.assertIsNone(self.scenes.free_confirmation_button(ui, dialog))
                self.assertIsNone(self.scenes.start_button(ui, dialog))
                with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=advance):
                    with self.assertRaises(self.common.BattleError) as error:
                        self.scenes.start_tavern(ui, lambda _frame: False)

                self.assertEqual(error.exception.status, "blocked")
                self.assertEqual(clicks, [(1164, 280)])

    def test_five_turns_confirm_only_the_selected_card_and_live_staff(self):
        used = set()
        scenes = []
        for turn, offers, before, after, chosen, position in (
            (1, (("drink", 10), ("food", 10), ("service", 5)), frozenset(), SERVICE, 2, self.policy.LEFT_BOTTOM),
            (2, (("drink", 80), ("service", 10), ("food", 80)), SERVICE, MISSING_FOOD, 1, self.policy.RIGHT_BOTTOM),
            (3, (("food", 5), ("drink", 10), ("service", 80)), MISSING_FOOD, FULL, 0, self.policy.RIGHT_TOP),
            (4, (("food", 5), ("drink", 10), ("service", 80)), FULL, FULL, 2, self.policy.CENTER_TOP),
            (5, (("food", 5), ("drink", 10), ("service", 80)), FULL, FULL, 2, self.policy.LEFT_TOP),
        ):
            cards = self.offers(*offers)
            available = frozenset(self.policy.STAFF) - used
            choices = self.Board(turn, "cards", cards, (before,) * 9)
            preview = self.Board(turn, "preview", cards, (after,) * 9, chosen)
            skills = self.Board(turn, "skills", cards, (after,) * 9, chosen, available=available)
            selected = self.Board(turn, "skills", cards, (after,) * 9, chosen,
                                  available=available, selected_skill=position)
            for frame, expect in (
                (choices, (104 + chosen * 100, 624)), (preview, (1184, 644)),
                (skills, (224 + position * 50, 104)), (selected, (1184, 644)),
            ):
                scenes.append((frame, expect))
            used.add(position)
        receipt = object()
        pending = iter([scenes[0], *scenes, (receipt, None)])
        frame, expected = next(pending)
        clock = 0
        actions = []

        def advance(seconds):
            nonlocal clock
            clock += seconds

        def click(x, y):
            nonlocal frame, expected
            self.assertEqual((x, y), expected)
            actions.append((x, y))
            frame, expected = next(pending)

        def board(_ui, frame):
            return frame if isinstance(frame, self.Board) else None

        def skill_button(_ui, frame, index):
            if index in frame.available:
                return 220 + index * 50, 100, 8, 8
            return None

        ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
        ui.close_overlays = lambda _frame: False
        ui.report = Mock()
        restart = Mock()
        with (
            patch.multiple(self.common, monotonic=lambda: clock, sleep=advance),
            patch.multiple(self.tavern, read_board=board, read_turn=lambda ui, frame: frame.turn,
                           read_phase=lambda ui, frame: frame.phase, skill_button=skill_button,
                           next_button=Mock(return_value=(1180, 640, 8, 8)),
                           decide_button=Mock(return_value=(1180, 640, 8, 8)),
                           settlement_visible=lambda ui, frame: frame is receipt),
            patch.object(self.tavern, "finish_tavern") as finish,
        ):
            self.assertEqual(self.tavern.run(ui, restart), "done")
        self.assertIs(frame, receipt)
        self.assertEqual(len(actions), 21)
        self.assertEqual(actions[:2], [(304, 624), (304, 624)])
        self.assertTrue(ui.submitted)
        restart.assert_not_called()
        finish.assert_called_once_with(ui)
        ui.report.assert_not_called()

    def test_missing_fourth_round_buffs_restart_before_playing_and_stop_at_three(self):
        cards = self.offers(("food", 5), ("drink", 10), ("service", 80))
        fourth = self.Board(4, "cards", cards, (MISSING_FOOD,) * 9)
        fifth = self.Board(5, "cards", cards, (FULL,) * 9)
        actions = Mock()
        ui = Mock()
        actions.restart.return_value = ui
        restart = actions.restart

        with (
            patch.object(self.tavern, "_open_board", return_value=fourth) as open_board,
            patch.object(self.tavern, "_pick_card", actions.pick),
            patch.object(self.tavern, "_confirm_card", actions.confirm),
            patch.object(self.tavern, "_pick_skill", actions.skill),
            patch.object(self.tavern, "_require_board", return_value=fifth),
            patch.object(self.tavern, "finish_tavern", actions.finish),
        ):
            actions.pick.side_effect = lambda ui, board: self.Board(board.turn, "preview", cards, board.cells, 0)
            actions.confirm.side_effect = lambda ui, board: (
                self.Board(board.turn, "skills", cards, board.cells, 0), 5,
            )
            self.assertEqual(self.tavern.run(ui, restart), "done")
        self.assertEqual(open_board.call_args_list, [call(ui, restarted=False)] + [call(ui, restarted=True)] * 3)
        self.assertEqual(actions.method_calls[:4], [call.restart(ui)] * 3 + [call.pick(ui, fourth)])
        actions.finish.assert_called_once_with(ui)
        self.assertIn(call("酒馆已重开3次，第4轮仍有角色缺少增益，本次继续完成营业"), ui.report.call_args_list)

    def test_rounds_two_and_three_choose_skills_from_live_buffs_after_five_percent(self):
        partial = (FULL,) * 8 + (MISSING_FOOD,)
        complete = (FULL,) * 9
        available = frozenset({self.policy.RIGHT_TOP, self.policy.CENTER_MIDDLE, self.policy.CENTER_BOTTOM})
        outcomes = (
            ("food", complete, self.policy.RIGHT_TOP),
            ("drink", partial, self.policy.CENTER_BOTTOM),
        )

        for turn, (category, after, position) in product((2, 3), outcomes):
            with self.subTest(turn=turn, category=category):
                cards = self.offers(("food", 80), ("drink", 10), (category, 5))
                choices = self.Board(turn, "cards", cards, partial)
                preview = self.Board(turn, "preview", cards, after, 2)
                skills = self.Board(turn, "skills", cards, after, 2, available=available)
                selected = self.Board(turn, "skills", cards, after, 2, available=available, selected_skill=position)
                next_round = self.Board(turn + 1, "cards", cards, complete)
                frames = iter((preview, skills, selected, next_round))
                frame, clock = choices, 0
                taps = []
                expected_taps = [(304, 624), (1184, 644), (224 + position * 50, 104), (1184, 644)]

                def advance(seconds):
                    nonlocal clock
                    clock += seconds

                def click(x, y):
                    nonlocal frame
                    self.assertEqual((x, y), expected_taps[len(taps)])
                    taps.append((x, y))
                    frame = next(frames)

                ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: frame, click=click))
                ui.close_overlays = lambda _frame: False
                ui.report = Mock()
                with (
                    patch.multiple(self.common, monotonic=lambda: clock, sleep=advance),
                    patch.multiple(self.tavern, read_board=lambda ui, frame: frame,
                                   read_turn=lambda ui, frame: frame.turn, read_phase=lambda ui, frame: frame.phase,
                                   skill_button=lambda ui, frame, index: (220 + index * 50, 100, 8, 8),
                                   next_button=Mock(return_value=(1180, 640, 8, 8)),
                                   decide_button=Mock(return_value=(1180, 640, 8, 8))),
                ):
                    self.assertIs(self.tavern._pick_card(ui, choices), preview)
                    self.assertEqual(taps, [(304, 624)])
                    self.assertEqual(self.tavern._confirm_card(ui, preview), (skills, 5))
                    self.assertIs(self.tavern._pick_skill(ui, skills, 5), next_round)

                self.assertEqual(taps, expected_taps)
                ui.report.assert_not_called()


if __name__ == "__main__":
    unittest.main()

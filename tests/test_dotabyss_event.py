import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
IMAGES = Path(__file__).with_name("images")


class TestDotAbyssEvent(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, event, event_stages, numbers
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
        self.cv2 = cv2
        self.np = np
        self.common = common
        self.event = event
        self.story = event_stages
        self.glyphs = numbers._number_glyphs()

    def frame(self, *marks):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        for name, x, y in marks:
            image = self.common.template(name)
            height, width = image.shape[:2]
            frame[y:y + height, x:x + width] = image
        return frame

    def carousel_page(self, active_x, *marks):
        return self.frame(
            ("common_adventures", 107, 21), ("event_carousel_previous", 544, 491),
            ("event_carousel_next", 1189, 491), ("event_page_active", active_x, 588),
            ("event_banner_period", 611, 560), ("event_banner_period", 918, 560), *marks,
        )

    def corridor(self):
        return self.frame(("common_back", 14, 12), ("event_header", 108, 24),
                          ("event_stage_tab_active", 888, 88))

    def story_stages(self, *, hard):
        frame = self.frame(("common_back", 14, 12), ("event_story_title", 110, 24),
                           ("event_stage_tab_active", 888, 88), ("event_story_tab_hard", 1048, 144),
                           ("event_story_row_hard", 710, 190), ("event_story_row_stamina", 1145, 234),
                           ("event_story_row_challenge", 1153, 210))
        picked, idle = (197, 98, 114), (57, 44, 46)
        for box, color in ((self.story.NORMAL_FILL, idle if hard else picked),
                           (self.story.HARD_FILL, picked if hard else idle)):
            x, y, width, height = box
            frame[y:y + height, x:x + width] = color
        return frame

    def test_story_stage_tab_opens_then_selects_hard_without_a_mission_marker(self):
        opening = self.frame(("common_back", 14, 12))
        story = self.frame(("common_back", 14, 12), ("event_story_title", 110, 24),
                           ("event_stage_tab_idle", 888, 88))
        normal = self.story_stages(hard=False)
        hard = self.story_stages(hard=True)
        elapsed = 0
        clicks = []

        def frame():
            if elapsed < .75:
                return opening
            if not clicks:
                return story
            return hard if len(clicks) == 3 else normal

        def click(x, y):
            clicks.append((x, y))

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = SimpleNamespace(screenshot=frame, click=click)
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep):
            opened = self.event._inspect_stages(self.common.BattleUI(device), opening)
        self.assertIs(opened, hard)
        self.assertEqual(len(clicks), 3)
        self.assertTrue(870 <= clicks[0][0] <= 1056 and 77 <= clicks[0][1] <= 119)
        self.assertTrue(all(985 <= x <= 1168 and 139 <= y <= 175 for x, y in clicks[1:]))

    def test_normal_never_authorizes_spend_even_with_hard_row_pixels_still_visible(self):
        normal = self.story_stages(hard=False)
        ui = self.common.BattleUI(None)
        self.assertFalse(self.story.story_hard_tab(ui, normal)[1])
        self.assertFalse(self.story.story_hard_evidence(ui, normal))
        self.assertFalse(self.event._stamina_stages(ui, normal))
        self.assertIsNone(self.event._pick_stamina_stage(ui, normal, 480))

    def test_sweep_reset_to_normal_at_zero_claims_both_mission_tabs(self):
        normal = self.story_stages(hard=False)
        with self.np.load(IMAGES / "dotabyss_mission_entry.npz") as data:
            normal[21:45, 588:703] = data["hud"]
            normal[304:373, 10:113] = data["caption"]

        def panel(daily, enabled):
            frame = self.frame(("event_mission_title", 520, 32), ("exploration_detail_close", 1115, 29),
                               ("event_mission_daily", 201, 99), ("event_mission_limited", 201, 157),
                               ("claims_bulk" if enabled else "claims_bulk_disabled", 570, 636))
            if not daily:
                frame[99:123, 201:285, 0] = 102
                frame[99:123, 201:285, 2] = 66
                frame[99:123, 201:285, 1] //= 2
                frame[157:181, 201:285, 0] = 207
                frame[157:181, 201:285, 2] = 33
                frame[157:181, 201:285, 1] = frame[157:181, 201:285, 1] // 2 + 99
            return frame

        frames = [normal, panel(True, True), panel(True, False), panel(False, True), panel(False, False), normal]
        elapsed, clicks = 0, []

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = SimpleNamespace(screenshot=lambda: frames[len(clicks)], click=lambda x, y: clicks.append((x, y)))
        ui = self.common.BattleUI(device, battle_task=True)
        with (patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep),
              patch.object(sys.modules["battles.claims"], "sleep", sleep)):
            self.assertIs(self.event._settle_event(ui, 400), normal)
            self.assertIsNone(self.event._pick_stamina_stage(ui, normal, 400))
            self.event.claim_activity_missions(ui)
        self.assertEqual(clicks, [(60, 312), (640, 649), (243, 169), (640, 649), (1133, 47)])

    def test_story_settlement_with_remaining_stamina_reselects_hard(self):
        normal, hard = (self.story_stages(hard=value) for value in (False, True))
        normal[21:45, 588:703] = self.cv2.imread(str(IMAGES / "dotabyss_story_event_older_hud.png"))
        elapsed, clicks = 0, []

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = SimpleNamespace(screenshot=lambda: hard if clicks else normal,
                                 click=lambda x, y: clicks.append((x, y)))
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep):
            self.assertIs(self.event._settle_event(self.common.BattleUI(device), 141), hard)
        self.assertEqual(clicks, [(1083, 155)])

    def replay_carousel(self, scenes, result, *, ignored_taps=()):
        scenes = iter(scenes)
        frame, expected = next(scenes)
        elapsed = 0
        ignored = []

        def click(x, y):
            nonlocal frame, expected
            if expected is not None and (x, y) in ignored_taps:
                ignored.append((x, y))
                return
            self.assertEqual((x, y), expected)
            frame, expected = next(scenes)

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        def swipe(*_args):
            self.fail("Unexpected carousel swipe")

        device = SimpleNamespace(screenshot=lambda: frame, click=click, swipe=swipe)
        with patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep):
            try:
                opened = self.event._open_battle_event(self.common.BattleUI(device))
            except self.common.BattleError:
                self.assertIsNone(expected)
                raise
        self.assertIs(opened, result)
        self.assertIsNone(expected)
        return ignored

    def test_carousel_checks_visible_page_left_then_right_without_moving(self):
        current = self.carousel_page(863, ("event_page_idle", 830, 585), ("event_page_idle", 890, 585))
        foreign = self.frame(("common_back", 14, 12))
        corridor = self.corridor()

        self.replay_carousel((
            (current, (711, 503)), (foreign, (48, 36)),
            (current, (1018, 503)), (corridor, None),
        ), corridor)

    def test_carousel_moves_after_both_rejections_and_stops_on_the_original_page(self):
        current = self.carousel_page(863, ("event_page_idle", 830, 585))
        wrapped = self.carousel_page(833, ("event_page_idle", 860, 585))
        foreign = self.frame(("common_back", 14, 12))

        self.replay_carousel((
            (current, (711, 503)), (foreign, (48, 36)),
            (current, (1018, 503)), (foreign, (48, 36)), (current, (1209, 511)),
            (wrapped, (711, 503)), (foreign, (48, 36)),
            (wrapped, (1018, 503)), (foreign, (48, 36)), (wrapped, (1209, 511)),
            (current, None),
        ), None)

    def test_carousel_skips_ended_left_banner_and_opens_active_right(self):
        current = self.carousel_page(863, ("event_banner_ended", 709, 560))
        corridor = self.corridor()

        self.replay_carousel(((current, (1018, 503)), (corridor, None)), corridor)

    def test_carousel_tries_right_after_left_taps_leave_the_verified_banner_unchanged(self):
        current = self.carousel_page(863)
        corridor = self.corridor()

        ignored = self.replay_carousel(
            ((current, (1018, 503)), (corridor, None)), corridor,
            ignored_taps=((711, 503), (729, 503), (693, 503)),
        )

        self.assertGreaterEqual(len(ignored), 2)
        self.assertEqual(ignored[0], (711, 503))

    def test_carousel_does_not_tap_right_if_left_click_changes_the_page(self):
        current = self.carousel_page(863)
        changed = self.carousel_page(833)

        with self.assertRaises(self.common.BattleError) as error:
            self.replay_carousel(((current, (711, 503)), (changed, None)), None)

        self.assertEqual(error.exception.status, "wrong_scene")

    def test_carousel_restores_original_page_if_returning_from_foreign_banner_resets_it(self):
        current = self.carousel_page(863)
        reset = self.carousel_page(833)
        foreign = self.frame(("common_back", 14, 12))
        corridor = self.corridor()

        self.replay_carousel((
            (current, (711, 503)), (foreign, (48, 36)), (reset, (1209, 511)),
            (current, (1018, 503)), (corridor, None),
        ), corridor)

    def test_forward_move_uses_active_page_even_if_idle_indicator_is_hidden(self):
        page = (("common_adventures", 107, 21), ("event_carousel_next", 1189, 491))
        first = self.frame(*page, ("event_page_active", 833, 588))
        second = self.frame(*page, ("event_page_active", 863, 588), ("event_banner_period", 611, 560))
        corridor = self.corridor()
        self.replay_carousel(((first, (1209, 511)), (second, (711, 503)), (corridor, None)), corridor)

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

    def test_story_hard_reads_native_stamina_and_cleared_stage_cost(self):
        frame = self.cv2.imread(str(IMAGES / "dotabyss_story_event_hard_stamina.png"))
        self.assertIsNotNone(frame)
        ui = self.common.BattleUI(None)
        for width in range(1275, 1286):
            with self.subTest(width=width):
                resized = self.cv2.resize(frame, (width, 720))
                scene = self.cv2.resize(resized, (1280, 720))
                self.assertTrue(self.event._stamina_stages(ui, scene))
                stamina = self.event._event_stamina(ui, scene)
                self.assertEqual(stamina, 383)
                self.assertEqual(self.event._pick_stamina_stage(ui, scene, stamina), (True, 1173, 357, 40))
                self.assertIsNone(self.event._pick_stamina_stage(ui, scene, 39))

    def test_story_stamina_prefers_the_stroke_mask_that_preserves_older_digits(self):
        crop = self.cv2.imread(str(IMAGES / "dotabyss_story_event_older_hud.png"))
        self.assertIsNotNone(crop)
        x, y, width, height = self.story.STORY_STAMINA
        frame = self.story_stages(hard=True)
        frame[y:y + height, x:x + width] = crop
        resized = self.cv2.resize(frame, (1279, 720))
        scene = self.cv2.resize(resized, (1280, 720))
        self.assertEqual(self.event._event_stamina(self.common.BattleUI(None), scene), 101)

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

    def test_story_detail_reads_native_balances_after_window_normalization(self):
        frame = self.cv2.imread(str(IMAGES / "dotabyss_story_event_detail_balance.png"))
        self.assertIsNotNone(frame)
        ui = self.common.BattleUI(None)
        for width in range(1275, 1286):
            with self.subTest(width=width):
                scene = self.cv2.resize(self.cv2.resize(frame, (width, 720)), (1280, 720))
                self.assertEqual(self.event._detail_balances(ui, scene, 40), (863, 823))
                self.assertIsNone(self.event._detail_balances(ui, scene, 41))

    def test_hard_boss_detail_verifies_423_to_383_before_skip(self):
        frame = self.frame(("event_detail_title", 561, 33), ("event_detail_stamina", 863, 570))
        with self.np.load(IMAGES / "dotabyss_story_event_423.npz") as sample:
            frame[562:606, 975:1220] = sample["balances"]
        ui = self.common.BattleUI(None)
        for width in range(1275, 1286):
            with self.subTest(width=width):
                scene = self.cv2.resize(self.cv2.resize(frame, (width, 720)), (1280, 720))
                self.assertEqual(self.event._detail_balances(ui, scene, 40), (423, 383))
                self.assertIsNone(self.event._detail_balances(ui, scene, 41))
                scene[565:603, 982:1072] = 0
                self.assertIsNone(self.event._detail_balances(ui, scene, 40))

    def test_story_detail_waits_for_421_balance_without_reopening(self):
        detail = self.frame(("event_detail_title", 561, 33), ("event_detail_stamina", 863, 570),
                            ("event_detail_skip", 549, 628))
        loading = detail.copy()
        with self.np.load(IMAGES / "dotabyss_daily_counters.npz") as sample:
            detail[562:606, 975:1220] = sample["balances"]
        elapsed = 0

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        ui = self.common.BattleUI(SimpleNamespace(screenshot=lambda: loading if elapsed < 2 else detail))
        with (patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep),
              patch.object(self.event, "_sweep_stage") as sweep):
            self.event._run_stage(ui, (True, 1173, 357, 40))
            with self.assertRaisesRegex(self.common.BattleError, "预期体力") as blocked:
                self.event._run_stage(ui, (True, 1173, 357, 41))
            self.assertEqual(blocked.exception.status, "blocked")
        self.assertEqual(self.event._detail_balances(ui, detail, 40), (421, 381))
        sweep.assert_called_once_with(ui, 40)

    def test_opening_story_detail_waits_through_transient_unreadable_stage_cost(self):
        stages = self.cv2.imread(str(IMAGES / "dotabyss_story_event_hard_stamina.png"))
        detail = self.cv2.imread(str(IMAGES / "dotabyss_story_event_detail_balance.png"))
        self.assertIsNotNone(stages)
        self.assertIsNotNone(detail)
        transition = stages.copy()
        transition[369:379, 1172:1216] //= 10
        elapsed = 0
        clicks = []

        def screenshot():
            if not clicks:
                return stages
            return transition if elapsed < clicks[0] + 1 else detail

        def click(x, y):
            self.assertEqual((x, y), (1173, 357))
            self.assertFalse(clicks)
            clicks.append(elapsed)

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        ui = self.common.BattleUI(SimpleNamespace(screenshot=screenshot, click=click))
        self.assertTrue(self.event._stamina_stages(ui, transition))
        with self.assertRaisesRegex(self.common.BattleError, "无法核对活动关卡的体力消耗"):
            self.event._pick_stamina_stage(ui, transition, 383)
        stage = self.event._pick_stamina_stage(ui, stages, self.event._event_stamina(ui, stages))
        with (
            patch.multiple(self.common, monotonic=lambda: elapsed, sleep=sleep),
            patch.object(self.event, "_sweep_stage") as sweep,
        ):
            self.event._run_stage(ui, stage)

        self.assertEqual(len(clicks), 1)
        sweep.assert_called_once_with(ui, 40)

    def test_short_sweep_dialog_moves_controls_in_opposite_directions(self):
        original = self.cv2.imread(str(IMAGES / "dotabyss_story_event_sweep.png"))
        ui = self.common.BattleUI(None)
        frame = original.copy()
        frame[:] = 0
        frame[73:473] = original[:400]
        frame[551:617] = original[624:690]
        event = self.event
        self.assertEqual(event._skip_spend(ui, frame, 40), ((14, 14), (585, 25)))
        self.assertIsNone(event._skip_spend(ui, frame, 41))
        region = event._shift_y(event.SKIP_CONFIRM, -event._skip_offset(ui, frame))
        self.assertIsNotNone(event.story_skip_confirm(ui, frame, region))
        self.assertIsNone(event.story_skip_confirm(ui, frame, event.SKIP_CONFIRM))

    def test_story_sweep_checks_exact_maximum_and_spend_after_window_normalization(self):
        frame = self.cv2.imread(str(IMAGES / "dotabyss_story_event_sweep.png"))
        self.assertIsNotNone(frame)
        ui = self.common.BattleUI(None)
        for width in (1275, 1279, 1280, 1281, 1285):
            with self.subTest(width=width):
                resized = self.cv2.resize(frame, (width, 720))
                scene = self.cv2.resize(resized, (1280, 720))
                counts, balances = self.event._skip_spend(ui, scene, 40)
                self.assertEqual((counts, balances), ((14, 14), (585, 25)))
                self.assertIsNotNone(self.event.story_skip_confirm(ui, scene, self.event.SKIP_CONFIRM))
                self.assertIsNone(self.event._skip_spend(ui, scene, 41))

        x, y, width, height = self.event.SKIP_BALANCES[1]
        frame[y:y + height, x:x + width] = 0
        self.assertIsNone(self.event._skip_spend(ui, frame, 40))


if __name__ == "__main__":
    unittest.main()

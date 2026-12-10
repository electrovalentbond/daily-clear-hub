import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"


class TestDotAbyssDisassembly(unittest.TestCase):
    def setUp(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, event, exploration
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
        self.np = np
        self.common = common
        self.event = event
        self.exploration = exploration
        self.elapsed = 0
        self.clock = patch.multiple(common, monotonic=lambda: self.elapsed, sleep=self.advance)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def advance(self, seconds):
        self.elapsed += seconds

    def frame(self, *templates):
        frame = self.np.zeros((720, 1280, 3), dtype=self.np.uint8)
        for name, x, y in templates:
            image = self.common.template(name)
            height, width = image.shape[:2]
            frame[y:y + height, x:x + width] = image
        return frame

    def confirmation(self, *, configured=True):
        marks = [
            ("common_disassembly", 558, 31),
            ("common_disassembly_cancel", 442, 626),
            ("idle_dismantle_confirm", 650, 623),
        ]
        if configured:
            marks.append(("idle_dismantle_settings", 379, 138))
        return self.frame(*marks)

    def replay(self, *scenes, battle_task=True):
        pending = list(scenes)

        def click(x, y):
            self.assertEqual((x, y), pending[0][1])
            pending.pop(0)

        self.addCleanup(lambda: self.assertEqual(len(pending), 1))
        return self.common.BattleUI(
            SimpleNamespace(screenshot=lambda: pending[0][0], click=click), battle_task=battle_task,
        )

    def test_battle_uses_disassembly_during_entry_and_settlement_without_a_receipt(self):
        source = self.frame()
        confirmation = self.confirmation()
        clear = self.frame(("common_clear", 10, 10), ("common_next", 1125, 625))
        home = self.frame(("common_home_active", 101, 640))
        ui = self.replay((source, (52, 52)), (confirmation, (743, 650)), (clear, (1192, 658)),
                         (confirmation, (743, 650)), (home, None))
        ui.battle(start=lambda frame: (50, 50, 4, 4) if frame is source else None)

    def test_disassembly_during_defeat_settlement_preserves_the_defeat(self):
        failed = self.frame(("common_failed", 10, 10), ("common_next", 1125, 625))
        home = self.frame(("common_home_active", 101, 640))
        ui = self.replay((failed, (1192, 658)), (self.confirmation(configured=False), (536, 650)), (home, None))
        with self.assertRaises(self.common.BattleError) as error:
            ui.battle()
        self.assertEqual(error.exception.status, "defeat")

    def test_battle_home_uses_configured_disassembly_from_the_first_frame(self):
        home = self.frame(("common_home_active", 101, 640))
        for battle_task, button in ((True, (743, 650)), (False, (536, 650))):
            with self.subTest(battle_task=battle_task):
                ui = self.replay((self.confirmation(), button), (home, None), battle_task=battle_task)
                ui.home()

    def test_event_preflight_reads_the_page_after_disassembly(self):
        quest = self.frame(("common_adventures", 107, 21))
        ui = self.replay((self.confirmation(), (743, 650)), (quest, None))
        self.assertIsNone(self.event._open_battle_event(ui))

    def test_exploration_handles_disassembly_before_or_after_a_swipe(self):
        source = self.frame(("exploration_list", 107, 23), ("exploration_reward_label", 482, 99))
        moved = source.copy()
        source[650:655, 100:540] = 180
        moved[650:655, 300:740] = 180
        confirmation = self.confirmation()
        for after_swipe in (False, True):
            with self.subTest(after_swipe=after_swipe):
                current = source if after_swipe else confirmation
                swiped = False

                def click(x, y):
                    nonlocal current
                    self.assertIs(current, confirmation)
                    self.assertEqual((x, y), (743, 650))
                    current = moved if swiped else source

                def swipe(*_args):
                    nonlocal current, swiped
                    self.assertIs(current, source)
                    self.assertFalse(swiped)
                    swiped = True
                    current = confirmation if after_swipe else moved

                device = SimpleNamespace(screenshot=lambda: current, click=click, swipe=swipe)
                clock = SimpleNamespace(monotonic=lambda: self.elapsed, sleep=self.advance)
                with patch.object(self.exploration, "time", clock):
                    result = self.exploration._scroll(self.common.BattleUI(device), 1, (100, 539))
                self.assertIs(result, moved)
                self.assertTrue(swiped)

    def test_configured_modal_resumes_navigation_without_repeating_a_quest_submit(self):
        source = self.frame()
        transition = self.frame()
        arrived = self.frame()
        confirmation = self.confirmation()
        receipt = self.frame(("idle_dismantle_header_text", 599, 155), ("idle_dialog_close", 1194, 152))
        for submit in (False, True):
            with self.subTest(submit=submit):
                self.elapsed = 0
                current = source
                confirmed_at = None
                clicks = []

                def screenshot():
                    if confirmed_at is not None:
                        delay = self.elapsed - confirmed_at
                        if delay >= 6 and current is confirmation:
                            return transition if delay < 6.5 else receipt
                    return current

                def click(x, y):
                    nonlocal current, confirmed_at
                    clicks.append((x, y))
                    if (x, y) == (52, 52):
                        current = confirmation if len(clicks) == 1 else arrived
                    elif (x, y) == (743, 650):
                        confirmed_at = self.elapsed
                    elif (x, y) == (1211, 169):
                        current = source

                ui = self.common.BattleUI(SimpleNamespace(screenshot=screenshot, click=click))
                callbacks = (lambda frame: (50, 50, 4, 4) if frame is source else None,
                             lambda frame: frame is arrived)
                if submit:
                    with self.assertRaises(self.common.BattleError) as error:
                        ui.navigate(*callbacks, description="出击", submit=True)
                    self.assertEqual(error.exception.status, "blocked")
                else:
                    ui.navigate(*callbacks, description="关卡详情")
                self.assertEqual(clicks, [(52, 52), (743, 650), (1211, 169)] + ([] if submit else [(52, 52)]))
                self.assertTrue(ui.submitted)

    def test_unresolved_batch_times_out_without_a_second_dismantle(self):
        confirmation = self.confirmation()
        loading = self.frame()
        for flickers in (False, True):
            with self.subTest(flickers=flickers):
                self.elapsed = 0
                clicks = []

                def screenshot():
                    return loading if flickers and 2 <= self.elapsed < 4 else confirmation

                device = SimpleNamespace(screenshot=screenshot, click=lambda x, y: clicks.append((x, y)))
                ui = self.common.BattleUI(device)
                with self.assertRaisesRegex(self.common.BattleError, "未能核实结算") as error:
                    ui.navigate(lambda _: None, lambda _: False, description="关卡详情", timeout=20)
                self.assertEqual(error.exception.status, "blocked")
                self.assertEqual(clicks, [(743, 650)])
                self.assertTrue(ui.submitted)

    def test_missing_configuration_or_inactive_confirm_only_allows_cancel(self):
        dimmed = self.confirmation()
        dimmed[623:677, 650:837] //= 2
        for frame in (self.confirmation(configured=False), dimmed):
            with self.subTest(frame=frame[645, 700].tolist()):
                self.elapsed = 0
                clicks = []
                device = SimpleNamespace(screenshot=lambda: frame, click=lambda x, y: clicks.append((x, y)))
                ui = self.common.BattleUI(device)
                with self.assertRaises(self.common.BattleError) as error:
                    ui.navigate(lambda _: (50, 50, 4, 4), lambda _: False, description="关卡详情")
                self.assertEqual(error.exception.status, "blocked")
                self.assertEqual(clicks, [(536, 650)])
                self.assertFalse(ui.submitted)


if __name__ == "__main__":
    unittest.main()

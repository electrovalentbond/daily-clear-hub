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
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
        self.np = np
        self.common = common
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

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"


class TestNetworkRetry(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, interception
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(str(exc))
            raise
        self.common, self.cv2, self.interception = common, cv2, interception
        self.elapsed = 0
        self.enterContext(patch.multiple(common, monotonic=lambda: self.elapsed, sleep=self.advance))
        self.blank = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.popup = self.blank.copy()
        for name, x, y in (("common_session_title", 521, 35),
                           ("common_network_communication", 482, 314),
                           ("common_network_retry", 583, 630)):
            asset = common.template(name)
            height, width = asset.shape[:2]
            self.popup[y:y + height, x:x + width] = asset

    def advance(self, seconds):
        self.elapsed += seconds

    def test_tavern_greeting_needs_both_headers_and_the_dialogue(self):
        ui = self.common.BattleUI(Mock())
        scene = self.blank.copy()
        scene[365:452, 590:1040] = (250, 243, 218)
        scene[333:361, 582:756] = (146, 49, 89)
        for name, x, y in (("tavern_scene_title", 108, 22),
                           ("tavern_scene_operations", 1113, 179)):
            self.assertIsNone(ui._overlay_button(scene))
            asset = self.common.template(name)
            h, w = asset.shape[:2]
            scene[y:y+h, x:x+w] = asset // 2
        self.assertEqual(ui._overlay_button(scene), (911, 421, 85, 24))
        scene[333:361, 582:756] = 0
        self.assertIsNone(ui._overlay_button(scene))

    def test_interception_reconnect_overlays_require_matching_controls(self):
        ui = self.common.BattleUI(Mock())
        scene = self.blank.copy()

        def place(name, x, y):
            asset = self.common.template(name)
            h, w = asset.shape[:2]
            scene[y:y+h, x:x+w] = asset

        place("common_error_title", 597, 31)
        place("common_sound_ok", 547, 626)
        self.assertIsNone(ui._overlay_button(scene))
        place("common_error_16", 698, 357)
        self.assertEqual(ui._overlay_button(scene)[:2], (547, 626))
        scene[358:383, 720:748] = 0
        self.assertIsNone(ui._overlay_button(scene))
        scene.fill(0)
        place("common_confirm", 608, 201)
        place("faction_sweep_close", 900, 199)
        self.assertIsNone(ui._overlay_button(scene))
        place("interception_title", 108, 21)
        self.assertEqual(ui._overlay_button(scene)[:2], (900, 199))
        self.assertIsNone(ui._overlay_button(scene // 3))

    def test_loading_error_30_requires_live_ok_and_rechecks_home(self):
        device = Mock()
        ui = self.common.BattleUI(device)
        scene = self.blank.copy()
        for name, x, y in (("common_error_title", 597, 31),
                           ("common_error_30", 700, 357),
                           ("common_sound_ok", 547, 626)):
            asset = self.common.template(name)
            h, w = asset.shape[:2]
            scene[y:y+h, x:x+w] = asset
        for top, bottom in ((31, 62), (357, 386), (626, 677)):
            dimmed = scene.copy()
            dimmed[top:bottom] //= 2
            self.assertIsNone(ui._recovery_button(dimmed))
        device.screenshot.side_effect = [scene] * 4 + [self.blank] * 4
        with patch.object(ui, "home_visible", side_effect=lambda frame: frame is self.blank):
            ui.home()
        device.click.assert_called_once_with(641, 651)
        self.assertFalse(ui.submitted)

    def test_connection_200_acknowledged_without_submitting(self):
        device = Mock()
        ui = self.common.BattleUI(device)
        scene = self.blank.copy()
        for name, x, y in (("common_session_title", 521, 31),
                           ("common_session_body", 436, 336),
                           ("common_sound_ok", 547, 626),
                           ("common_connection_200", 831, 336)):
            asset = self.common.template(name)
            h, w = asset.shape[:2]
            scene[y:y+h, x:x+w] = asset
        device.screenshot.side_effect = [scene, self.blank]
        self.assertIs(ui.capture(), self.blank)
        device.click.assert_called_once_with(641, 651)
        self.assertFalse(ui.submitted)
        scene[336:364, 867:890] = 0
        self.assertIsNone(ui._network_button(scene))

    def test_native_timeout_resumes_interception_without_reopening_the_map(self):
        scene = self.cv2.imread(str(Path(__file__).with_name("images") / "dotabyss_interception_changed_power.png"))
        for width in (1275, 1280, 1285):
            with self.subTest(width=width):
                device = Mock()
                popup = self.cv2.resize(self.popup, (width, 720))
                device.screenshot.side_effect = [popup, popup, self.cv2.resize(scene, (width, 720))]
                ui = self.common.BattleUI(device, battle_task=True)
                handled = {self.interception.SLOTS[0]}
                active, _ = self.interception._available(ui, handled)
                self.assertEqual(active, list(self.interception.SLOTS[1:]))
                device.click.assert_called_once_with(int(640.5 * width / 1280), 645)
                self.assertFalse(ui.submitted)

    def test_resize_waits_for_exact_frame_before_retrying_network(self):
        device = Mock()
        narrow = self.cv2.resize(self.popup, (1262, 720))
        device.screenshot.side_effect = [narrow, narrow, self.popup[:, :1275], self.popup, self.blank]
        ui = self.common.BattleUI(device)
        ui.restore_window = Mock()
        self.assertIs(ui.capture(), self.blank)
        ui.restore_window.assert_called_once_with()
        device.click.assert_called_once_with(640, 645)
        self.assertAlmostEqual(ui.task_time(), 0)

    def test_resize_after_submission_preserves_step_and_does_not_replay_click(self):
        device = Mock()
        destination = self.blank.copy()

        def screenshot():
            if device.click.called and not ui.restore_window.called:
                return self.popup[:680]
            return self.blank if self.elapsed < 10 else destination

        device.screenshot.side_effect = screenshot
        ui = self.common.BattleUI(device)
        ui.restore_window = Mock(side_effect=lambda: self.advance(5))
        ui.close_overlays = lambda frame: False
        result = ui.navigate(lambda frame: (100, 120, 40, 40) if frame is self.blank else None,
                             lambda frame: frame is destination, description="迎击战出击", timeout=8, submit=True)
        self.assertIs(result, destination)
        ui.restore_window.assert_called_once_with()
        device.click.assert_called_once_with(120, 140)

    def test_stale_frames_time_out_and_diagnostics_do_not_resize_again(self):
        device = Mock()
        device.screenshot.return_value = self.cv2.resize(self.popup, (1262, 720))
        ui = self.common.BattleUI(device)
        ui.restore_window = Mock()
        with self.assertRaises(self.common.BattleError) as raised:
            ui.capture()
        self.assertEqual(raised.exception.status, "resolution")
        with self.assertRaises(self.common.BattleError):
            ui.capture(raw=True, recover=False)
        ui.restore_window.assert_called_once_with()
        device.click.assert_not_called()

    def test_network_wait_preserves_step_budget_and_never_repeats_a_submit(self):
        clicks = []
        destination = self.blank.copy()

        def screenshot():
            if clicks and self.elapsed < 8:
                return self.popup
            # The original button can remain visible while the server catches up.
            return self.blank if self.elapsed < 14 else destination

        ui = self.common.BattleUI(SimpleNamespace(screenshot=screenshot, click=lambda x, y: clicks.append((x, y))))
        ui.close_overlays = lambda frame: False
        result = ui.navigate(lambda frame: (100, 120, 40, 40) if frame is self.blank else None,
                             lambda frame: frame is destination, description="迎击战出击", timeout=9, submit=True)
        self.assertIs(result, destination)
        self.assertTrue(ui.submitted)
        self.assertEqual(clicks, [(120, 140)] + [(640, 645)] * 3)
        self.assertLess(ui.task_time(), 9)

    def test_retry_requires_all_three_matches_and_a_bright_button(self):
        device = Mock()
        ui = self.common.BattleUI(device)
        for top, bottom in ((35, 68), (314, 345), (630, 661)):
            frame = self.popup.copy()
            frame[top:bottom] //= 3
            device.screenshot.return_value = frame
            self.assertIs(ui.capture(), frame)
        device.click.assert_not_called()

    def test_stuck_retry_is_bounded_and_diagnostics_are_read_only(self):
        device = Mock()
        device.screenshot.return_value = self.popup
        ui = self.common.BattleUI(device)
        with self.assertRaisesRegex(self.common.BattleError, "网络连接") as raised:
            ui.capture()
        self.assertEqual(raised.exception.status, "blocked")
        self.assertIs(ui.capture(raw=True, recover=False), self.popup)
        self.assertEqual(device.click.call_args_list, [call(640, 645)] * self.common.NETWORK_RETRY_LIMIT)

    def test_retry_then_session_expiry_still_raises_403(self):
        expired = self.popup.copy()
        body = self.common.template("common_session_body")
        h, w = body.shape[:2]
        expired[336:336 + h, 414:414 + w] = body
        device = Mock()
        device.screenshot.side_effect = [self.popup, expired]
        ui = self.common.BattleUI(device)
        with self.assertRaises(self.common.SessionExpired):
            ui.capture(raw=True)
        device.click.assert_called_once_with(640, 645)

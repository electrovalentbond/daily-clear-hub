import sys
import unittest
from ctypes import POINTER, cast, wintypes
from pathlib import Path
from unittest.mock import Mock, call, patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
HWND = 0x1_1234_5678
PREVIOUS_DPI = -2
FRAME_WIDTH = 16
FRAME_HEIGHT = 39


class TestDotAbyssWindowResize(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(PROJECT), *sys.path]):
            from battles import win32_window

        self.window = win32_window
        self.elapsed = 0
        self.on_sleep = None
        self.client_size = (1275, 720)
        self.user32 = Mock()
        self.user32.SetThreadDpiAwarenessContext.return_value = PREVIOUS_DPI
        self.user32.GetClientRect.side_effect = self.read_client
        self.user32.GetWindowRect.side_effect = self.read_outer
        self.user32.IsIconic.return_value = False
        self.user32.IsZoomed.return_value = False
        self.user32.SetWindowPos.return_value = True
        patches = patch.multiple(win32_window, _load_user32=lambda: self.user32,
                                 monotonic=lambda: self.elapsed, sleep=self.sleep)
        patches.start()
        self.addCleanup(patches.stop)

    def sleep(self, duration):
        self.elapsed += duration
        if self.on_sleep is not None:
            notify, self.on_sleep = self.on_sleep, None
            notify()

    def read_client(self, hwnd, pointer):
        self.assertEqual(hwnd, HWND)
        rect = cast(pointer, POINTER(wintypes.RECT)).contents
        rect.right, rect.bottom = self.client_size
        return True

    def read_outer(self, hwnd, pointer):
        self.assertEqual(hwnd, HWND)
        self.assertFalse(self.user32.IsZoomed.return_value)
        rect = cast(pointer, POINTER(wintypes.RECT)).contents
        rect.left, rect.top = -1600, 80
        width, height = self.client_size
        rect.right = rect.left + width + FRAME_WIDTH
        rect.bottom = rect.top + height + FRAME_HEIGHT
        return True

    def schedule_resize(self, hwnd, _insert_after, _left, _top, width, height, _flags):
        self.assertEqual(hwnd, HWND)

        def apply_resize():
            self.client_size = width - FRAME_WIDTH, height - FRAME_HEIGHT

        self.on_sleep = apply_resize
        return True

    def test_exact_size_leaves_the_bound_window_untouched(self):
        self.client_size = (1280, 720)

        self.assertEqual(self.window.resize_client_area(HWND, 1280, 720), (1280, 720))

        self.user32.ShowWindowAsync.assert_not_called()
        self.user32.GetWindowRect.assert_not_called()
        self.user32.SetWindowPos.assert_not_called()
        self.assertEqual(self.user32.SetThreadDpiAwarenessContext.call_args_list,
                         [call(-4), call(PREVIOUS_DPI)])

    def test_narrow_client_uses_live_frame_delta_and_waits_for_windows(self):
        self.user32.SetWindowPos.side_effect = self.schedule_resize

        self.assertEqual(self.window.resize_client_area(HWND, 1280, 720), (1275, 720))

        self.assertEqual(self.client_size, (1280, 720))
        self.assertGreater(self.elapsed, 0)
        self.user32.SetWindowPos.assert_called_once_with(
            HWND, None, 0, 0, 1280 + FRAME_WIDTH, 720 + FRAME_HEIGHT,
            0x0002 | 0x0004 | 0x0010 | 0x4000,
        )

    def test_maximized_window_is_restored_before_measuring_its_borders(self):
        self.client_size = (1920, 1040)
        self.user32.IsZoomed.return_value = True
        self.user32.SetWindowPos.side_effect = self.schedule_resize

        def restore(hwnd, command):
            self.assertEqual((hwnd, command), (HWND, 9))

            def apply_restore():
                self.client_size = (1275, 720)
                self.user32.IsZoomed.return_value = False

            self.on_sleep = apply_restore
            return True

        self.user32.ShowWindowAsync.side_effect = restore

        self.assertEqual(self.window.resize_client_area(HWND, 1280, 720), (1920, 1040))

        self.assertEqual(self.client_size, (1280, 720))
        self.user32.ShowWindowAsync.assert_called_once_with(HWND, 9)

    def test_accepted_request_with_unchanged_client_reports_actual_size(self):
        with self.assertRaisesRegex(self.window.WindowResizeError, "1275×720"):
            self.window.resize_client_area(HWND, 1280, 720)

        self.user32.SetWindowPos.assert_called_once()
        self.assertGreater(self.elapsed, 0)
        self.user32.SetThreadDpiAwarenessContext.assert_called_with(PREVIOUS_DPI)


if __name__ == "__main__":
    unittest.main()

"""MaaFramework capture and foreground input for one bound Dot Abyss window."""

from ctypes import wintypes
from pathlib import Path
from time import sleep

from maa.controller import Win32Controller
from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
from maa.toolkit import Toolkit

from .win32_cursor import park_cursor
from .win32_window import SW_RESTORE, _load_user32


class DeviceError(RuntimeError):
    pass


class GameDevice:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.user32 = _load_user32()
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        self.bring_to_front()

        # job.py and the tavern pretask both run in the Hub runtime directory.
        if not Toolkit.init_option(Path.cwd()):
            raise DeviceError("无法初始化 MaaFramework")
        capture = MaaWin32ScreencapMethodEnum
        self.controller = Win32Controller(
            hwnd, screencap_method=capture.FramePool | capture.ScreenDC,
            mouse_method=MaaWin32InputMethodEnum.Seize,
            keyboard_method=MaaWin32InputMethodEnum.Seize,
        )
        self._wait(self.controller.post_connection(), "连接窗口")
        if not self.controller.set_screenshot_use_raw_size(True):
            raise DeviceError("无法设置游戏窗口原始截图尺寸")

    @staticmethod
    def _wait(job, action):
        if not job.wait().succeeded:
            raise DeviceError(f"游戏窗口操作失败（{action}）")

    def bring_to_front(self):
        windows = self.user32
        if windows.IsIconic(self.hwnd):
            windows.ShowWindowAsync(self.hwnd, SW_RESTORE)
            sleep(.5)
        for attempt in range(3):
            if windows.GetForegroundWindow() == self.hwnd:
                return
            if attempt:
                # Release the foreground lock before retrying activation.
                windows.keybd_event(0x12, 0, 0, 0)
                windows.keybd_event(0x12, 0, 2, 0)
            windows.SetForegroundWindow(self.hwnd)
            sleep(.25)
        if windows.GetForegroundWindow() != self.hwnd:
            raise DeviceError("无法切换到绑定的游戏窗口")

    def park_cursor(self):
        return self.user32.GetForegroundWindow() == self.hwnd and park_cursor(self.hwnd)

    def screenshot(self):
        self._wait(self.controller.post_screencap(), "截图")
        frame = self.controller.cached_image
        if frame is None or not frame.size:
            raise DeviceError("游戏窗口截图为空")
        return frame

    def click(self, x, y):
        self.bring_to_front()
        self._wait(self.controller.post_click(int(x), int(y)), "点击")

    def swipe(self, x1, y1, x2, y2, duration):
        self.bring_to_front()
        self._wait(self.controller.post_swipe(int(x1), int(y1), int(x2), int(y2), int(duration)), "拖动")

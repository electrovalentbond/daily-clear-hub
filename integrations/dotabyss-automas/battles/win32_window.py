"""Resize the bound Windows game window in physical client pixels."""

from ctypes import POINTER, byref, c_void_p, wintypes
from time import monotonic, sleep


PER_MONITOR_AWARE_V2 = -4
SW_RESTORE = 9
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_ASYNCWINDOWPOS = 0x4000


class WindowResizeError(RuntimeError):
    pass


def _load_user32():
    from ctypes import WinDLL

    user32 = WinDLL("user32")
    hwnd, rect = wintypes.HWND, POINTER(wintypes.RECT)
    user32.SetThreadDpiAwarenessContext.argtypes = (c_void_p,)
    user32.SetThreadDpiAwarenessContext.restype = c_void_p
    user32.GetClientRect.argtypes = (hwnd, rect)
    user32.GetWindowRect.argtypes = (hwnd, rect)
    user32.IsIconic.argtypes = (hwnd,)
    user32.IsZoomed.argtypes = (hwnd,)
    user32.ShowWindowAsync.argtypes = (hwnd, wintypes.INT)
    user32.SetWindowPos.argtypes = (hwnd, hwnd, *([wintypes.INT] * 4), wintypes.UINT)
    return user32


def _rect_size(get_rect, hwnd, description):
    rect = wintypes.RECT()
    if not get_rect(hwnd, byref(rect)):
        raise WindowResizeError(f"无法读取{description}尺寸")
    return rect.right - rect.left, rect.bottom - rect.top


def _wait_for(check):
    deadline = monotonic() + 2
    while not check():
        if monotonic() >= deadline:
            return False
        sleep(.05)
    return True


def resize_client_area(hwnd, width, height):
    """Set the requested client size and return the original client size."""
    user32 = _load_user32()
    previous_dpi = user32.SetThreadDpiAwarenessContext(PER_MONITOR_AWARE_V2)
    if not previous_dpi:
        raise WindowResizeError("无法切换到物理像素坐标")
    try:
        def client_size():
            return _rect_size(user32.GetClientRect, hwnd, "游戏客户区")

        target = width, height
        original = client_size()
        if original == target:
            return original

        if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
            if not user32.ShowWindowAsync(hwnd, SW_RESTORE) or not _wait_for(
                lambda: not (user32.IsZoomed(hwnd) or user32.IsIconic(hwnd))
            ):
                raise WindowResizeError("无法将游戏恢复为可调整的窗口")

        client_width, client_height = client_size()
        if (client_width, client_height) != target:
            outer_width, outer_height = _rect_size(user32.GetWindowRect, hwnd, "游戏外框")
            # Preserve the current title bar and borders when converting client to outer size.
            flags = SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
            if not user32.SetWindowPos(hwnd, None, 0, 0, outer_width + width - client_width,
                                       outer_height + height - client_height, flags):
                raise WindowResizeError("Windows 拒绝调整游戏窗口")
            if not _wait_for(lambda: client_size() == target):
                actual_width, actual_height = client_size()
                raise WindowResizeError(f"游戏客户区仍为 {actual_width}×{actual_height}")
        return original
    finally:
        user32.SetThreadDpiAwarenessContext(previous_dpi)

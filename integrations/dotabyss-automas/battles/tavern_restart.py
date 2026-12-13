"""Run the tavern before AUTO-MAS binds its fixed Win32 controller."""

import os
import re
import subprocess
from ctypes import wintypes
from functools import lru_cache
from time import monotonic, sleep

import cv2

from .claims import _gold_button
from .common import BattleError, ClickRetry, ServerMaintenance, SessionExpired, template
from .tavern import run


PRODUCTS = {"ドットアビス": "dotabyss_cl", "ドットアビスX": "dotabyss_x_cl"}
WM_CLOSE = 0x0010
EXIT_TITLE = (530, 181, 231, 66)
EXIT_BODY = (500, 315, 280, 64)
EXIT_CONFIRM = (645, 449, 208, 63)
EXIT_TIMEOUT = 15


@lru_cache(maxsize=1)
def _user32():
    from ctypes import WinDLL

    user32 = WinDLL("user32")
    user32.IsWindow.argtypes = (wintypes.HWND,)
    user32.IsWindow.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.PostMessageW.restype = wintypes.BOOL
    return user32


def _window_exists(hwnd):
    return bool(_user32().IsWindow(hwnd))


def _request_close(hwnd):
    return bool(_user32().PostMessageW(hwnd, WM_CLOSE, 0, 0))


def _windows(toolkit, *, title=None):
    return {
        getattr(window.hwnd, "value", window.hwnd): window.window_name
        for window in toolkit.find_desktop_windows()
        if window.class_name == "UnityWndClass" and window.window_name in PRODUCTS
        and (title is None or window.window_name == title)
    }


def _wait_window(toolkit, *, timeout, title=None, exclude=()):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        matches = {hwnd: name for hwnd, name in _windows(toolkit, title=title).items() if hwnd not in exclude}
        if len(matches) == 1:
            return next(iter(matches.items()))
        if matches:
            raise BattleError("检测到多个像素深渊窗口，无法确认本次酒馆窗口", status="window")
        sleep(.5)
    raise BattleError("未找到酒馆的游戏窗口，请确认已配置 DMM 或 UU 启动", status="window")


def _launch_uri(project, title):
    product = PRODUCTS[title]
    launcher = project / "daily-clear-dmm.ps1"
    command = [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", str(launcher), "-Game", "dotabyss", "-ResolveDotAbyssUri", product,
    ]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                                timeout=25, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BattleError("无法读取酒馆重开所需的 DMM 启动设置", status="blocked") from exc
    uri = result.stdout.strip()
    pattern = rf"dmmgameplayer://(?:play/[a-z0-9_-]+/{product}/cl/win|{product}/cl/general(?:/[a-z0-9_-]+)?)/?"
    if result.returncode or not re.fullmatch(pattern, uri, flags=re.IGNORECASE):
        raise BattleError("酒馆重开需要此游戏版本的 DMM 官方快捷方式，请在酒馆重开设置中指定", status="blocked")
    return uri


def _exit_button(ui, frame):
    if frame is None or not ui.find_bright("common_exit_title", frame, region=EXIT_TITLE):
        return None
    x, y, width, height = EXIT_BODY
    body = (frame[y:y + height, x:x + width].min(axis=2) >= 190).astype("uint8")
    label = (template("tavern_exit_body").min(axis=2) >= 190).astype("uint8")
    if cv2.matchTemplate(body, label, cv2.TM_CCOEFF_NORMED).max() < .91:
        return None
    button = ui.find("tavern_exit_confirm", frame, region=EXIT_CONFIRM)
    return button if button and _gold_button(frame, button) else None


def _close_game(ui, hwnd):
    # MaaFramework StopApp terminates the process. The window close message lets
    # the client finish saving and show its own exit confirmation if needed.
    if not _request_close(hwnd) and _window_exists(hwnd):
        raise BattleError("Windows 未接受酒馆游戏窗口的关闭请求", status="window")
    deadline = ui.task_time() + EXIT_TIMEOUT
    confirm = ClickRetry(ui, submit=True)
    while ui.task_time() < deadline and _window_exists(hwnd):
        try:
            # Navigation helpers cancel this dialog during normal daily tasks.
            button = _exit_button(ui, ui.capture())
            if _window_exists(hwnd):
                confirm.step(button)
        except (OSError, RuntimeError) as exc:
            if _window_exists(hwnd) and isinstance(exc, BattleError) and exc.status != "resolution":
                raise
            # Capture and input can fail as Windows tears down the old window.
            confirm.step(None)
        sleep(.25)
    if _window_exists(hwnd):
        detail = "已点击退出确认" if confirm.clicks else "未识别到退出确认"
        raise BattleError(f"{detail}，但旧游戏窗口未关闭", status="window")


def run_pretask(project, toolkit, attach, report, record_failure):
    hwnd, title = _wait_window(toolkit, timeout=20)
    ui = None
    uri = None

    def restart(current):
        nonlocal hwnd, ui, uri
        # Resolve and validate the same edition's launcher while the old window is still open.
        if uri is None:
            uri = _launch_uri(project, title)
        previous = _windows(toolkit)
        if previous.get(hwnd) != title:
            raise BattleError("酒馆原窗口已变化，停止重开", status="window")
        if any(handle != hwnd and _window_exists(handle) for handle in previous):
            raise BattleError("检测到其他游戏窗口正在运行，停止酒馆重开", status="window")
        _close_game(current, hwnd)
        if _window_exists(hwnd) or any(_window_exists(handle) for handle in _windows(toolkit)):
            raise BattleError("检测到仍在运行或新出现的游戏窗口，停止酒馆重开", status="window")
        ui = None
        try:
            os.startfile(uri)
        except OSError as exc:
            raise BattleError("DMM 未能重新启动酒馆的游戏版本", status="window") from exc
        hwnd, _ = _wait_window(toolkit, timeout=120, title=title, exclude=previous)
        sleep(2)
        ui = attach(hwnd)
        ui.home()
        return ui

    try:
        ui = attach(hwnd)
        run(ui, restart)
        ui.home()
        report("酒馆日常完成")
    except ServerMaintenance:
        report("因游戏更新维护跳过酒馆")
    except SessionExpired:
        report("酒馆遇到游戏错误代码 403，交给后续启动任务处理")
    except BattleError:
        if ui is not None:
            record_failure(ui)
        raise

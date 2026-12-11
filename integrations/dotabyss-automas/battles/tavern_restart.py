"""Run the tavern before AUTO-MAS binds its fixed Win32 controller."""

import os
import re
import subprocess
from time import monotonic, sleep

from .common import BattleError, ServerMaintenance, SessionExpired
from .tavern import run


PRODUCTS = {"ドットアビス": "dotabyss_cl", "ドットアビスX": "dotabyss_x_cl"}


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


def _close_game(ui):
    controller = ui.device.ctrl
    job = controller.post_stop_app("")
    deadline = monotonic() + 10
    while controller.connected and monotonic() < deadline:
        if job.job_id <= 0 or job.failed:
            break
        sleep(.25)
    if controller.connected:
        raise BattleError("未能关闭本次酒馆绑定的游戏窗口", status="window")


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
        _close_game(current)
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

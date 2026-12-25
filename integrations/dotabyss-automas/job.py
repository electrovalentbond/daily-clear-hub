"""Run one Dot Abyss task on the selected game window."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import import_module
from pathlib import Path
from tempfile import gettempdir
from time import monotonic, sleep


BATTLE_HANDLERS = {
    "adventure_forces": ("faction", "run"),
    "adventure_intercept": ("interception", "run"),
    "expedition": ("exploration", "run"),
    "mirror_corridor": ("event", "run"),
    "main_story": ("main_story", "run"),
}
TASK_HANDLERS = {
    "claim_gifts_new": ("claims", "claim_gifts"),
    "character_gifts": ("character_gifts", "run"),
    "claim_missions": ("claims", "claim_missions"),
    "claim_idle_reward": ("idle", "run"),
    "daily_pack": ("free_pack", "run"),
    **BATTLE_HANDLERS,
}


def run_local_task(task, ui, report, *, record_failure=False):
    from battles.common import BattleError, ServerMaintenance, SessionExpired

    module, handler = TASK_HANDLERS[task]
    run = getattr(import_module(f"battles.{module}"), handler)
    for attempt in range(2):
        try:
            status = run(ui)
        except (SessionExpired, ServerMaintenance):
            raise
        except BattleError as exc:
            report(str(exc))
            if record_failure:
                save_failure_frame(task, ui, report)
            if exc.status == "defeat":
                recover_home(ui, report)
                return exc.status
            # Keep the final failure visible for AUTO-MAS's own screenshot. The next
            # task returns home if it does not recognize the current scene.
            if attempt or exc.status != "wrong_scene" or ui.submitted or not recover_home(ui, report):
                return exc.status
            report("已返回主城，重新进入本项任务")
        else:
            recover_home(ui, report)
            return status


def save_failure_frame(task, ui, report, *, frame=None):
    import cv2
    from battles.common import ServerMaintenance, SessionExpired

    path = Path(gettempdir()) / "daily-clear-dotabyss" / f"{task}.png"
    try:
        wrote, image = cv2.imencode(".png", ui.capture(raw=True, recover=False) if frame is None else frame)
        if wrote:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(image.tobytes())
            report(f"恢复前截图 {path}")
    except (SessionExpired, ServerMaintenance):
        raise
    except (OSError, RuntimeError, cv2.error):
        pass  # Diagnostics must not change the task's recovery outcome.


def recover_home(ui, report):
    from battles.common import ServerMaintenance, SessionExpired

    try:
        ui.home()
    except (SessionExpired, ServerMaintenance):
        raise
    except (OSError, RuntimeError) as exc:
        report(f"返回主城失败（{exc}）")
        return False
    return True


def _capture_after_resize(ui, target):
    from battles.common import BattleError

    # FramePool can briefly return the previous client size after a native resize.
    deadline = monotonic() + 2
    while True:
        try:
            frame = ui.capture(raw=True)
        except BattleError as exc:
            if exc.status != "resolution" or monotonic() >= deadline:
                raise
        else:
            height, width = frame.shape[:2]
            if (width, height) == target or monotonic() >= deadline:
                return width, height
        sleep(.10)


def _add_job_paths():
    # Isolated Python does not put the adapter's directory on sys.path.
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]


def game_ui(hwnd, report, *, battle_task=False):
    from battles.common import SCENE_HEIGHT, SCENE_WIDTH, BattleError, BattleUI
    from battles.win32_window import WindowResizeError, resize_client_area
    from dotabyss_agent.device import GameDevice, Toolkit

    target_size = SCENE_WIDTH, SCENE_HEIGHT
    original_size = None
    bound_title = None

    def bound_window(title):
        return next((item for item in Toolkit.find_desktop_windows()
                     if getattr(item.hwnd, "value", item.hwnd) == hwnd
                     and item.window_name in {title, "ドットアビス", "ドットアビスX"}
                     and item.class_name == "UnityWndClass"), None)

    def restore_window():
        window = bound_window(bound_title)
        if window is None or window.window_name != bound_title:
            raise BattleError("原绑定游戏窗口已关闭或发生变化", status="window")
        try:
            resize_client_area(hwnd, *target_size)
        except (WindowResizeError, OSError) as exc:
            raise BattleError(f"无法恢复游戏客户区（{exc}）", status="resolution") from exc

    class BoundGameDevice(GameDevice):
        @staticmethod
        def _find_window(title):
            nonlocal original_size, bound_title
            window = bound_window(title)
            if window is not None:
                bound_title = window.window_name
                try:
                    # Size this exact window before GameDevice connects its Win32 capture.
                    original_size = resize_client_area(hwnd, *target_size)
                except (WindowResizeError, OSError) as exc:
                    report(f"未能自动调整游戏窗口（{exc}）")
            return window

        def park_cursor(self):
            from battles.win32_cursor import park_cursor

            if self.is_foreground():
                return park_cursor(self.hwnd)
            return False

    device = BoundGameDevice()
    if not device.ctrl.set_screenshot_use_raw_size(True):
        raise BattleError("无法读取游戏窗口截图", status="window")
    device.bring_to_front()
    ui = BattleUI(device, battle_task=battle_task)
    ui.report = report
    ui.restore_window = restore_window
    return ui, original_size, target_size


def _check_size(ui, original_size, target_size, report):
    if original_size == target_size:
        ui.capture()
        return
    width, height = _capture_after_resize(ui, target_size)
    if (width, height) != target_size:
        report(f"当前截图为 {width}×{height}，按兼容尺寸继续")
    elif original_size is not None:
        report(f"已将游戏客户区从 {original_size[0]}×{original_size[1]} 调整至 {width}×{height}")


def task_status(task: str, hwnd: int, report=lambda _message: None, *, record_failure=False) -> str:
    _add_job_paths()
    try:
        from battles.common import BattleError, SessionExpired
        from dotabyss_agent.device import DeviceError
    except (ImportError, OSError):
        return "setup"

    try:
        ui, original_size, target_size = game_ui(hwnd, report, battle_task=task in BATTLE_HANDLERS)
        _check_size(ui, original_size, target_size, report)
        if task == "prepare_home":
            ui.home()
            return "done"
        if task == "shutdown":
            return "done"  # The agent will close the bound native controller after this check.
        return run_local_task(task, ui, report, record_failure=record_failure)
    except SessionExpired as exc:
        report(str(exc))
        if record_failure:
            save_failure_frame(f"{task}-403", ui, report, frame=exc.frame)
        return exc.status
    except BattleError as exc:
        report(str(exc))
        return exc.status
    except DeviceError:
        return "window"
    except ImportError:
        return "setup"


def tavern_pretask() -> int:
    _add_job_paths()

    def report(message):
        print(message, flush=True)

    try:
        from battles.common import BattleError
        from battles.tavern_restart import run_pretask
        from dotabyss_agent.device import DeviceError, Toolkit
    except (ImportError, OSError):
        report("酒馆本机依赖未就绪，请重新安装 Dot Abyss 接入")
        return 1

    def attach(hwnd):
        ui, original_size, target_size = game_ui(hwnd, report)
        _check_size(ui, original_size, target_size, report)
        return ui

    try:
        run_pretask(Path(__file__).resolve().parent, Toolkit, attach, report,
                    lambda ui: save_failure_frame("tavern", ui, report))
    except BattleError as exc:
        report(str(exc))
        return 1
    except (DeviceError, OSError):
        report("未能连接本次酒馆的像素深渊窗口")
        return 1
    return 0


def main() -> None:
    if sys.argv[1:] == ["--tavern"]:
        raise SystemExit(tavern_pretask())
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("hwnd", type=int)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    details = []
    try:
        status = task_status(args.task, args.hwnd, details.append, record_failure=True)
    except Exception:
        status = "error"
    result = {"task": args.task, "status": status}
    if details:
        result["detail"] = "。".join(details)
    args.result.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()

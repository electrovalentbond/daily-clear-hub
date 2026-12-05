"""Run one Dot Abyss task on the selected game window."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import import_module
from pathlib import Path


TASK_HANDLERS = {
    "claim_gifts_new": ("claims", "claim_gifts"),
    "claim_missions": ("claims", "claim_missions"),
    "claim_idle_reward": ("idle", "run"),
    "daily_pack": ("free_pack", "run"),
    "adventure_forces": ("faction", "run"),
    "adventure_intercept": ("interception", "run"),
    "expedition": ("exploration", "run"),
    "mirror_corridor": ("event", "run"),
}


def run_local_task(task, ui, report):
    from battles.common import BattleError

    module, handler = TASK_HANDLERS[task]
    run = getattr(import_module(f"battles.{module}"), handler)
    try:
        status = run(ui)
        ui.home()
    except BattleError as exc:
        report(str(exc))
        if exc.status == "defeat":
            try:
                ui.home()
            except BattleError as recovery:
                report(str(recovery))
            except (OSError, RuntimeError):
                report("战斗失败后无法控制游戏窗口返回主页")
        return exc.status
    return status


def task_status(task: str, hwnd: int, report=lambda _message: None) -> str:
    # Isolated Python does not put the adapter's directory on sys.path.
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]
    try:
        from battles.common import BattleError, BattleUI
        from dotabyss_agent.device import DeviceError, GameDevice, Toolkit
    except (ImportError, OSError):
        return "setup"

    class BoundGameDevice(GameDevice):
        @staticmethod
        def _find_window(title):
            # Reuse upstream Win32 capture/input while keeping AUTO-MAS's exact selection.
            return next((window for window in Toolkit.find_desktop_windows()
                         if getattr(window.hwnd, "value", window.hwnd) == hwnd
                         and window.window_name in {title, "ドットアビス", "ドットアビスX"}
                         and window.class_name == "UnityWndClass"), None)

    try:
        device = BoundGameDevice()
        if not device.ctrl.set_screenshot_use_raw_size(True):
            return "window"
        device.bring_to_front()
        frame = device.screenshot()
        if frame.shape[:2] != (720, 1280):
            return "resolution"
        ui = BattleUI(device)
        if task == "prepare_home":
            ui.home()
            return "done"
        return run_local_task(task, ui, report)
    except BattleError as exc:
        report(str(exc))
        return exc.status
    except DeviceError:
        return "window"
    except ImportError:
        return "setup"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("hwnd", type=int)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    details = []
    try:
        status = task_status(args.task, args.hwnd, details.append)
    except Exception:
        status = "error"
    result = {"task": args.task, "status": status}
    if details:
        result["detail"] = "。".join(details)
    args.result.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()

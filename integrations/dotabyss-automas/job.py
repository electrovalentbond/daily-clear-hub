"""Run one Dot Abyss task on the selected game window."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import import_module
from pathlib import Path
from tempfile import gettempdir


BATTLE_HANDLERS = {
    "adventure_forces": ("faction", "run"),
    "adventure_intercept": ("interception", "run"),
    "expedition": ("exploration", "run"),
    "mirror_corridor": ("event", "run"),
}
TASK_HANDLERS = {
    "claim_gifts_new": ("claims", "claim_gifts"),
    "claim_missions": ("claims", "claim_missions"),
    "claim_idle_reward": ("idle", "run"),
    "daily_pack": ("free_pack", "run"),
    **BATTLE_HANDLERS,
}


def run_local_task(task, ui, report, *, record_failure=False):
    from battles.common import BattleError, SessionExpired

    module, handler = TASK_HANDLERS[task]
    run = getattr(import_module(f"battles.{module}"), handler)
    for attempt in range(2):
        try:
            status = run(ui)
        except SessionExpired:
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
    from battles.common import SessionExpired

    path = Path(gettempdir()) / "daily-clear-dotabyss" / f"{task}.png"
    try:
        wrote, image = cv2.imencode(".png", ui.capture(raw=True) if frame is None else frame)
        if wrote:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(image.tobytes())
            report(f"恢复前截图 {path}")
    except SessionExpired:
        raise
    except (OSError, RuntimeError, cv2.error):
        pass  # Diagnostics must not change the task's recovery outcome.


def recover_home(ui, report):
    from battles.common import SessionExpired

    try:
        ui.home()
    except SessionExpired:
        raise
    except (OSError, RuntimeError) as exc:
        report(f"返回主城失败（{exc}）")
        return False
    return True


def task_status(task: str, hwnd: int, report=lambda _message: None, *, record_failure=False) -> str:
    # Isolated Python does not put the adapter's directory on sys.path.
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]
    try:
        from battles.common import BattleError, BattleUI, SessionExpired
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

        def park_cursor(self):
            from battles.win32_cursor import park_cursor

            if self.is_foreground():
                return park_cursor(self.hwnd)
            return False

    try:
        device = BoundGameDevice()
        if not device.ctrl.set_screenshot_use_raw_size(True):
            return "window"
        device.bring_to_front()
        ui = BattleUI(device, battle_task=task in BATTLE_HANDLERS)
        ui.report = report
        ui.capture()  # Validate the viewport before dispatching any task.
        if task == "prepare_home":
            ui.home()
            return "done"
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


def main() -> None:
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

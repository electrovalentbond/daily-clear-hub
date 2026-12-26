"""Restore reliable DMM mouse input and close the bound game window."""

from __future__ import annotations

import argparse
import json
from pathlib import Path, PureWindowsPath


DMM_RESOURCES = {"DMM", "DMM插件汉化版"}
DMM_PATH = "resource/DMM"
COMPAT_MOUSE = "SendMessageWithCursorPos"
ANDROID_ACTION = {"type": "StopApp", "param": {"package": "com.bandainamcoent.idolmaster_gakuen"}}
DMM_SHUTDOWN = {"Shutdown": {"action": {"type": "StopApp", "param": {"package": ""}}}}


def pc_input(project: dict) -> dict:
    controllers = [item for item in project["controller"] if item.get("name") == "PC"]
    if len(controllers) != 1 or controllers[0].get("type") != "Win32":
        raise ValueError("MaaGakumasu PC controller has changed")
    win32 = controllers[0].get("win32")
    if (not isinstance(win32, dict) or win32.get("class_regex") != "UnityWndClass"
            or win32.get("window_regex") != "gakumas"
            or win32.get("mouse") not in (COMPAT_MOUSE, "PostMessageWithCursorPos")):
        raise ValueError("MaaGakumasu Win32 window or mouse method has changed")
    return win32


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def patch(interface: Path) -> bool:
    project = json.loads(interface.read_text(encoding="utf-8-sig"))
    win32 = pc_input(project)
    dmm_path = PureWindowsPath(DMM_PATH)
    dmm = [
        resource for resource in project.get("resource", [])
        if any(PureWindowsPath(path) == dmm_path for path in resource.get("path", []))
    ]
    if {resource.get("name") for resource in dmm} != DMM_RESOURCES or not all(
        resource.get("controller") == ["PC"] for resource in dmm
    ):
        raise ValueError("MaaGakumasu DMM resource layout has changed")

    base = interface.parent / "resource/base/pipeline/Shutdown.json"
    node = json.loads(base.read_text(encoding="utf-8-sig")).get("Shutdown", {})
    if node.get("action") != ANDROID_ACTION or node.get("recognition", {}).get("type") != "DirectHit":
        raise ValueError("MaaGakumasu base Shutdown node has changed")

    overlay = interface.parent / DMM_PATH / "pipeline/Shutdown.json"
    add_shutdown = not overlay.exists()
    if not add_shutdown and json.loads(overlay.read_text(encoding="utf-8-sig")) != DMM_SHUTDOWN:
        raise ValueError("MaaGakumasu already has a different DMM Shutdown node")

    # An explicit empty package makes Win32 StopApp use the bound HWND's PID.
    # Omitting the field would inherit the Android package from the base resource.
    if add_shutdown:
        write_json(overlay, DMM_SHUTDOWN)
    # v1.6.0 switched to asynchronous mouse messages. Keep the v1.5.4
    # synchronous click path without changing the upstream keyboard method.
    if win32["mouse"] != COMPAT_MOUSE:
        win32["mouse"] = COMPAT_MOUSE
        write_json(interface, project)
        return True
    return add_shutdown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", type=Path)
    args = parser.parse_args()
    try:
        patch(args.interface)
    except (FileNotFoundError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"DCH_INCOMPATIBLE {exc}\n")


if __name__ == "__main__":
    main()

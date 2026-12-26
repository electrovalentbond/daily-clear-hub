"""Apply MaaGakumasu DMM input, shop popup and shutdown fixes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path, PureWindowsPath


DMM_RESOURCES = {"DMM", "DMM插件汉化版"}
DMM_PATH = "resource/DMM"
COMPAT_MOUSE = "SendMessageWithCursorPos"
SHOP_OVERLAY = "resource/DMM/pipeline/HubShopPopup.json"
SHOP_TASKS = ("ShoppingCoinGacha", "ShoppingDailyExchange", "ShoppingPack")
POPUP = "HubCloseShopPopup"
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


def shop_overlay(root: Path) -> dict:
    base = root / "resource/base"
    if not (base / "image/close_icon.png").is_file():
        raise ValueError("MaaGakumasu shop close template missing")
    # The dimmed Home icon still matches behind the paid promotion. Only
    # consider the bottom-centre X, below the price, before navigation.
    overlay = {
        POPUP: {
            "recognition": {"type": "TemplateMatch", "param": {
                "template": "close_icon.png", "roi": [300, 1130, 120, 120], "threshold": 0.88,
            }},
            "action": {"type": "Click", "param": {}},
            "post_delay": 600,
            "max_hit": 3,
        }
    }
    for task in (*SHOP_TASKS, "Award"):
        nodes = json.loads((base / f"pipeline/{task}.json").read_text(encoding="utf-8-sig"))
        entry = nodes[task]["next"]
        if not isinstance(entry, list) or "[JumpBack]CloseRoundButton" not in entry:
            raise ValueError(f"MaaGakumasu {task} navigation changed")
        overlay[task] = {"next": [f"[JumpBack]{POPUP}", *entry]}
        if task in SHOP_TASKS:
            click = task + "Click"
            if nodes[click]["next"] != [task + "Start"]:
                raise ValueError(f"MaaGakumasu {click} navigation changed")
            overlay[click] = {"next": [f"[JumpBack]{POPUP}", task + "Start"]}
    return overlay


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

    shop = interface.parent / SHOP_OVERLAY
    add_shop = project["version"].lstrip("v") != "1.5.4"
    if add_shop:
        content = shop_overlay(interface.parent)
        if shop.exists():
            if json.loads(shop.read_text(encoding="utf-8-sig")) != content:
                raise ValueError("MaaGakumasu shop overlay differs from expected patch")
            add_shop = False
        if add_shop:
            write_json(shop, content)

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
    return add_shutdown or add_shop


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

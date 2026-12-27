"""Apply MaaGakumasu DMM input, shop popup and shutdown fixes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path, PureWindowsPath


DMM_RESOURCES = {"DMM", "DMM插件汉化版"}
DMM_PATH = "resource/DMM"
COMPAT_MOUSE = "SendMessageWithCursorPos"
SHOP_OVERLAY = "resource/DMM/pipeline/HubShopPopup.json"
SHOP_AGENT = "agent/custom/action/shop.py"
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


COIN_ANCHOR = '        reco_detail = context.run_recognition("ShoppingCoinGachaCount", image)'
COIN_PATCH = '''        # Daily Clear Hub: the green friend coin moves independently of the gacha list.
        if context.get_node_data("HubGachaConfirm"):
            friend_slots = []
            for row in range(3):
                for col in range(2):
                    x, y = 330 + 196 * col, 65 + 56 * row
                    icon = image[y-14:y+14, x-14:x+14, :3].astype("int16")
                    b, g, r = icon[:, :, 0], icon[:, :, 1], icon[:, :, 2]
                    if ((g > r + 30) & (g > b + 40)).sum() >= 120:
                        friend_slots.append((row, col))
            # Keep page selection independent of the balance panel. Do not
            # attribute the same balance to another gacha on an unknown layout.
            layout = {k: slot for k, slot in layout.items() if k != "friend" and slot not in friend_slots}
            if len(friend_slots) == 1:
                layout["friend"] = friend_slots[0]
            else:
                logger.warning("无法确认好友币位置，跳过好友扭蛋")
'''


def patch_coin_reader(agent: Path) -> bool:
    source = agent.read_text(encoding="utf-8-sig")
    if COIN_PATCH + COIN_ANCHOR in source:
        return False
    if (source.count(COIN_ANCHOR) != 1 or "Daily Clear Hub: the green friend coin" in source
            or 'for key, (row, col) in layout.items():' not in source.split(COIN_ANCHOR)[1]):
        raise ValueError("MaaGakumasu gacha balance reader changed")
    updated = source.replace(COIN_ANCHOR, COIN_PATCH + COIN_ANCHOR)
    compile(updated, str(agent), "exec")
    temporary = agent.with_suffix(".tmp")
    temporary.write_text(updated, encoding="utf-8")
    temporary.replace(agent)
    return True


def exchange_guards(base: Path) -> dict:
    for template in ("cancel.png", "decide.png", "shopping_exchange_runout.png"):
        if not (base / "image" / template).is_file():
            raise ValueError(f"Missing shop template: {template}")
    gacha = json.loads((base / "pipeline/ShoppingCoinGacha.json").read_text(encoding="utf-8-sig"))
    daily = json.loads((base / "pipeline/ShoppingDailyExchange.json").read_text(encoding="utf-8-sig"))
    startup = json.loads((base / "pipeline/StartUp.json").read_text(encoding="utf-8-sig"))
    checks = startup["StartUpTestScreen"]["next"]
    if not isinstance(checks, list) or "[JumpBack]ClickCenter" not in checks:
        raise ValueError("MaaGakumasu startup screen checks changed")
    if (gacha["ShoppingCoinGachaDecide"]["next"] != [
            "ShoppingCoinButton", "[JumpBack]CloseButton", "[JumpBack]ClickCenter"]
            or daily["ShoppingDailyExchangeBuy"]["recognition"]["param"]["template"]
            != ["decide.png", "shopping_exchange_runout.png"]
            or daily["ShoppingDailyExchangeMoney"]["next"] != [
                "ShoppingFreeRefresh", "ShoppingDailyExchangeAPController"]
            or daily["ShoppingDailyExchangeAP"]["next"] != ["BackHome"]):
        raise ValueError("MaaGakumasu exchange flow changed")

    # Disabled decisions still match decide.png at 0.95. Require the bright
    # orange background as well, and only click inside the matched button.
    confirm = {
        "recognition": "And",
        "all_of": [
            {"recognition": "TemplateMatch", "template": "decide.png",
             "roi": [360, 1100, 310, 135], "threshold": 0.90},
            {"recognition": "ColorMatch", "method": 4, "roi": [550, 1135, 45, 45],
             "lower": [235, 90, 10], "upper": [255, 195, 100], "count": 500},
        ],
        "action": "Click", "post_delay": 600,
    }
    wait = {"recognition": "DirectHit", "action": "DoNothing", "post_delay": 450,
            "post_wait_freezes": 0, "timeout": 4000}
    cancel = "HubCancelShopDialog"
    cancel_match = {"recognition": "TemplateMatch", "template": "cancel.png",
                    "threshold": 0.88, "roi": [50, 1100, 310, 135]}
    return {
        cancel: {**cancel_match, "action": "Click", "post_delay": 600, "max_hit": 3},
        # Recover a game left open by a stopped run. Require both buttons
        # and the red insufficient-balance warning before cancelling.
        "StartUpTestScreen": {"next": ["[JumpBack]HubResumeGacha", *checks]},
        "HubResumeGacha": {
            "recognition": "And", "all_of": [
                cancel_match, confirm["all_of"][0],
                {"recognition": "ColorMatch", "method": 4, "roi": [200, 1030, 320, 55],
                 "lower": [220, 30, 30], "upper": [255, 155, 160], "count": 300},
            ],
            "action": "Click", "max_hit": 2, "post_delay": 800, "next": ["BackHome"],
        },
        "ShoppingCoinGachaDecide": {**wait, "next": ["HubGachaConfirm", cancel]},
        "HubGachaConfirm": {
            **confirm, "next": ["ShoppingCoinButton", cancel, "[JumpBack]CloseButton",
                                "[JumpBack]HubGachaDismiss"],
            "timeout": 5000,
        },
        "HubGachaDismiss": {
            "action": "Click", "target": [0, 0, 50, 50], "max_hit": 3, "post_delay": 600,
        },
        # The sold-out toast is drawn over other products. Clicking it opens
        # an unrelated purchase dialog and obscures the AP tab.
        "ShoppingDailyExchangeBuy": {
            **wait, "next": ["HubAlreadyExchanged", "HubExchangeConfirm", cancel],
        },
        "HubAlreadyExchanged": {
            "recognition": "TemplateMatch", "template": "shopping_exchange_runout.png",
            "action": "DoNothing", "post_delay": 900,
        },
        "HubExchangeConfirm": confirm,
        **{key: {"next": [f"[JumpBack]{cancel}", *daily[key]["next"]]}
           for key in ("ShoppingDailyExchangeMoney", "ShoppingDailyExchangeAP")},
    }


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
    agent_changed = False
    if add_shop:
        previous = shop_overlay(interface.parent)
        content = {**previous, **exchange_guards(interface.parent / "resource/base")}
        if shop.exists():
            installed = json.loads(shop.read_text(encoding="utf-8-sig"))
            if installed not in (previous, content):
                raise ValueError("MaaGakumasu shop overlay differs from expected patch")
            add_shop = installed != content
        agent_changed = patch_coin_reader(interface.parent / SHOP_AGENT)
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
    return add_shutdown or add_shop or agent_changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", type=Path)
    args = parser.parse_args()
    try:
        patch(args.interface)
    except (FileNotFoundError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        parser.exit(2, f"DCH_INCOMPATIBLE {exc}\n")


if __name__ == "__main__":
    main()

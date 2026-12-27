import json
import unittest
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.patch_maagakumas import COIN_ANCHOR, SHOP_AGENT, SHOP_OVERLAY, patch, shop_overlay


class GakumasShutdownTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.interface = self.root / "interface.json"
        self.android = self.root / "resource/base/pipeline/Shutdown.json"
        self.dmm = self.root / "resource/DMM/pipeline/Shutdown.json"
        self.dmm_startup = self.dmm.with_name("StartUp.json")
        self.android.parent.mkdir(parents=True)
        self.dmm.parent.mkdir(parents=True)
        self.project = {
            "name": "MaaGakumasu",
            "version": "v1.5.4",
            "interface_version": 2,
            "controller": [
                {"name": "模拟器", "type": "Adb"},
                {"name": "PC", "type": "Win32", "win32": {
                    "class_regex": "UnityWndClass", "window_regex": "gakumas",
                    "mouse": "SendMessageWithCursorPos", "keyboard": "SendMessageWithCursorPos",
                }},
            ],
            "resource": [
                {"name": "官服", "path": ["./resource/base"], "controller": ["模拟器", "PlayCover"]},
                {"name": "插件版汉化", "path": ["./resource/base", "./resource/zh_CN"],
                 "controller": ["模拟器", "PlayCover"]},
                {"name": "DMM", "path": ["./resource/base", "./resource/DMM"], "controller": ["PC"]},
                {"name": "DMM插件汉化版", "path": ["./resource/base", "./resource/zh_CN", "./resource/DMM"],
                 "controller": ["PC"]},
            ],
        }
        self.android_pipeline = {
            "Shutdown": {
                "recognition": {"type": "DirectHit", "param": {}},
                "action": {"type": "StopApp", "param": {"package": "com.bandainamcoent.idolmaster_gakuen"}},
            },
        }
        self.write_interface()
        self.write_json(self.android, self.android_pipeline)
        self.write_json(self.android.with_name("StartUp.json"), {
            "StartUpTestScreen": {"next": ["StartUpHomeFlag", "[JumpBack]ClickCenter"]}})
        self.write_json(self.dmm_startup, {"StartUpStartGame": {"action": {"type": "DoNothing"}}})
        self.shop = self.root / SHOP_OVERLAY
        template = self.root / "resource/base/image/close_icon.png"
        template.parent.mkdir()
        template.touch()
        for name in ("cancel.png", "decide.png", "shopping_exchange_runout.png"):
            template.with_name(name).touch()
        self.agent = self.root / SHOP_AGENT
        self.agent.parent.mkdir(parents=True)
        self.agent.write_text(
            "class Shop:\n    def run(self, context, image, layout):\n" + COIN_ANCHOR +
            "\n        for key, (row, col) in layout.items():\n            pass\n        return layout\n"
        )
        for name in ("ShoppingCoinGacha", "ShoppingDailyExchange", "ShoppingPack", "Award"):
            nodes = {name: {"next": ["[JumpBack]BackHome", "[JumpBack]CloseRoundButton"]}}
            if name != "Award":
                nodes[name + "Click"] = {"next": [name + "Start"]}
            if name == "ShoppingCoinGacha":
                nodes[name + "Decide"] = {"next": [
                    "ShoppingCoinButton", "[JumpBack]CloseButton", "[JumpBack]ClickCenter"]}
            if name == "ShoppingDailyExchange":
                nodes[name + "Buy"] = {"recognition": {"param": {
                    "template": ["decide.png", "shopping_exchange_runout.png"]}}}
                nodes[name + "Money"] = {"next": ["ShoppingFreeRefresh", name + "APController"]}
                nodes[name + "AP"] = {"next": ["BackHome"]}
            self.write_json(self.android.with_name(name + ".json"), nodes)

    @staticmethod
    def write_json(path, data, encoding="utf-8"):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding=encoding)

    def write_interface(self):
        self.write_json(self.interface, self.project, encoding="utf-8-sig")

    def test_adds_dmm_shutdown_overlay_without_changing_base_or_interface(self):
        unchanged = {path: path.read_bytes() for path in (self.interface, self.android, self.dmm_startup)}

        self.assertTrue(patch(self.interface))
        self.assertFalse(self.shop.exists())
        self.assertEqual(
            json.loads(self.dmm.read_text(encoding="utf-8")),
            {"Shutdown": {"action": {"type": "StopApp", "param": {"package": ""}}}},
        )
        installed = self.dmm.read_bytes()
        self.assertFalse(patch(self.interface))
        self.assertEqual(self.dmm.read_bytes(), installed)
        for path, content in unchanged.items():
            self.assertEqual(path.read_bytes(), content)

    def test_repairs_mouse_even_when_shutdown_is_already_patched(self):
        patch(self.interface)
        for version, name in (("v1.6.0", "MaaGakumasu"), ("v1.7.1", "DailyClearHubUuGakumas")):
            with self.subTest(version=version):
                self.project.update(version=version, name=name)
                win32 = self.project["controller"][1]["win32"]
                win32.update(mouse="PostMessageWithCursorPos", keyboard="PostMessageWithCursorPos")
                self.write_interface()
                self.assertTrue(patch(self.interface))
                win32["mouse"] = "SendMessageWithCursorPos"
                self.assertEqual(json.loads(self.interface.read_text(encoding="utf-8")), self.project)
                self.assertFalse(patch(self.interface))

    def test_shop_overlay_closes_before_home_and_resumes_each_shop(self):
        self.project["version"] = "v1.7.1"
        self.write_interface()
        self.assertTrue(patch(self.interface))
        overlay = json.loads(self.shop.read_text(encoding="utf-8"))
        close = overlay["HubCloseShopPopup"]
        self.assertEqual(close["recognition"]["param"]["roi"], [300, 1130, 120, 120])
        self.assertEqual(close["recognition"]["param"]["template"], "close_icon.png")
        self.assertEqual(close["action"], {"type": "Click", "param": {}})
        jump = "[JumpBack]HubCloseShopPopup"
        for task in ("ShoppingCoinGacha", "ShoppingDailyExchange", "ShoppingPack", "Award"):
            self.assertEqual(overlay[task]["next"], [jump, "[JumpBack]BackHome", "[JumpBack]CloseRoundButton"])
            if task != "Award":
                self.assertEqual(overlay[task + "Click"]["next"], [jump, task + "Start"])
        self.assertFalse(patch(self.interface))

    def test_changed_shop_flow_is_not_overwritten(self):
        self.project["version"] = "v1.7.1"
        self.write_interface()
        file = self.android.with_name("ShoppingPack.json")
        nodes = json.loads(file.read_text(encoding="utf-8"))
        nodes["ShoppingPackClick"]["next"].append("NewNode")
        self.write_json(file, nodes)
        with self.assertRaisesRegex(ValueError, "ShoppingPackClick"):
            patch(self.interface)
        self.assertFalse(self.shop.exists())
        self.assertFalse(self.dmm.exists())

    def test_upgrade_popup_patch_and_bound_gacha_retries(self):
        self.project["version"] = "v1.7.1"
        self.write_interface()
        self.write_json(self.shop, shop_overlay(self.root))
        self.assertTrue(patch(self.interface))
        overlay = json.loads(self.shop.read_text(encoding="utf-8"))
        self.assertEqual(overlay["ShoppingCoinGachaDecide"]["next"], ["HubGachaConfirm", "HubCancelShopDialog"])
        self.assertEqual(overlay["HubGachaConfirm"]["all_of"][1]["recognition"], "ColorMatch")
        self.assertEqual(overlay["HubGachaDismiss"]["max_hit"], 3)
        self.assertEqual(overlay["HubAlreadyExchanged"]["action"], "DoNothing")
        self.assertEqual(overlay["ShoppingDailyExchangeMoney"]["next"][0], "[JumpBack]HubCancelShopDialog")
        self.assertFalse(patch(self.interface))

    def test_changed_balance_reader_stops_install(self):
        self.project["version"] = "v1.7.1"
        self.write_interface()
        self.agent.write_text("# changed")
        with self.assertRaisesRegex(ValueError, "balance reader"):
            patch(self.interface)
        self.assertFalse(self.shop.exists())

    def test_green_friend_coin_moves_without_reusing_its_balance(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("requires numpy")
        self.project["version"] = "v1.7.1"
        self.write_interface()
        patch(self.interface)
        namespace = {"logger": Mock()}
        exec(self.agent.read_text(encoding="utf-8"), namespace)
        run = namespace["Shop"]().run
        layout = {"friend": (0, 0), "anomaly": (1, 1)}
        image = np.zeros((1280, 720, 3), dtype=np.uint8)
        image[110:134, 514:538] = (40, 190, 90)
        context = Mock()
        self.assertEqual(run(context, image, layout), {"friend": (1, 1)})
        image[55:75, 320:340] = (40, 190, 90)
        self.assertNotIn("friend", run(context, image, layout))
        context.get_node_data.return_value = None
        self.assertEqual(run(context, image, layout), layout)

    def test_rejects_unknown_input_before_writing_either_patch(self):
        self.project["controller"][1]["win32"]["mouse"] = "Seize"
        self.write_interface()
        before = self.interface.read_bytes()
        with self.assertRaisesRegex(ValueError, "mouse"):
            patch(self.interface)
        self.assertEqual(self.interface.read_bytes(), before)
        self.assertFalse(self.dmm.exists())

    def test_requires_both_pc_resources(self):
        resources = self.project["resource"]
        for absent in ("DMM", "DMM插件汉化版"):
            with self.subTest(resource=absent):
                self.project["resource"] = [resource for resource in resources if resource["name"] != absent]
                self.write_interface()
                with self.assertRaises(ValueError):
                    patch(self.interface)
                self.assertFalse(self.dmm.exists())

    def test_rejects_an_overlay_shared_with_an_android_resource(self):
        self.project["resource"][0]["path"].append("./resource/DMM")
        self.write_interface()
        with self.assertRaises(ValueError):
            patch(self.interface)
        self.assertFalse(self.dmm.exists())

    def test_rejects_an_unexpected_base_shutdown_node(self):
        self.android_pipeline["Shutdown"]["action"]["param"]["package"] = "com.example.other"
        self.write_json(self.android, self.android_pipeline)
        with self.assertRaises(ValueError):
            patch(self.interface)
        self.assertFalse(self.dmm.exists())

    def test_preserves_an_incompatible_existing_dmm_overlay(self):
        self.write_json(self.dmm, {"Shutdown": {"action": {"type": "DoNothing"}}})
        before = self.dmm.read_bytes()
        with self.assertRaises(ValueError):
            patch(self.interface)
        self.assertEqual(self.dmm.read_bytes(), before)

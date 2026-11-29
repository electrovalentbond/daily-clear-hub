from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from scripts import register_maintenance as maintenance


class MaintenanceRegistrationTests(TestCase):
    def test_reregister_preserves_existing_queue_ids_names_and_accounts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            hub = root / "Hub Checkout"
            tools = root / "Daily Tools"
            for path in (hub / ".venv/Scripts/python.exe", hub / "integrations/maintenance-automas/run.py"):
                path.parent.mkdir(parents=True)
                path.touch()

            check_id, apply_id, unrelated_id, check_user = (str(uuid4()) for _ in range(4))
            check = maintenance.settings_for(tools, 36163, "check", hub_root=hub)
            check["Info"]["Name"] = "保留我的名称"
            check["Run"]["RunTimeLimit"] = 23
            configs = {check_id: check, unrelated_id: {"Info": {"Name": "开始更新"}}}
            users = {check_id: {check_user: {"Info": {"Status": True}}}}
            actions = []

            def fake_request(port, url, payload):
                self.assertEqual(port, 36163)
                endpoint = url.removeprefix("/api/scripts/")
                reply = {"code": 200, "status": "success"}
                actions.append(endpoint)
                if endpoint == "get":
                    reply["index"] = [{"uid": uid, "type": "GeneralConfig"} for uid in configs]
                    reply["data"] = configs
                elif endpoint == "add":
                    self.assertEqual(payload, {"type": "General"})
                    reply["scriptId"] = apply_id
                elif endpoint == "update":
                    self.assertEqual(payload["scriptId"], apply_id)
                    configs[apply_id] = payload["data"]
                elif endpoint == "user/get":
                    reply["data"] = users.get(payload["scriptId"], {})
                elif endpoint == "user/add":
                    self.assertEqual(payload["scriptId"], apply_id)
                    reply["userId"] = str(uuid4())
                elif endpoint == "user/update":
                    users[apply_id] = {payload["userId"]: payload["data"]}
                else:
                    self.fail(f"Unexpected registration route {url}")
                return reply

            with patch.object(maintenance, "_check_health"), patch.object(maintenance, "_request", fake_request):
                ids = maintenance.register(tools, 36163, hub_root=hub)
                self.assertEqual(ids, {"check": check_id, "apply": apply_id})
                self.assertEqual(actions.count("add"), 1)
                self.assertEqual(actions.count("user/add"), 1)
                actions.clear()
                self.assertEqual(maintenance.register(tools, 36163, hub_root=hub), ids)
                self.assertEqual(actions, ["get", "user/get", "user/get"])

            self.assertEqual(configs[check_id]["Info"]["Name"], "保留我的名称")
            self.assertEqual(configs[check_id]["Run"]["RunTimeLimit"], 23)
            check_log = Path(configs[check_id]["Script"]["LogPath"])
            apply_log = Path(configs[apply_id]["Script"]["LogPath"])
            self.assertEqual((check_log.parent.name, apply_log.parent.name), ("check", "apply"))
            self.assertTrue(check_log.is_file() and apply_log.is_file())
            config = Path(configs[apply_id]["Script"]["ConfigPath"])
            self.assertEqual(json.loads(config.read_text(encoding="utf-8")), {"selected": [], "proxy": ""})

    def test_recognizes_runner_and_root_without_matching_another_hub(self):
        tools = Path("C:/Users/Tester/Daily Tools")
        hub = Path("D:/Hub")
        profile = maintenance.settings_for(tools, 36163, "apply", hub_root=hub)
        self.assertTrue(maintenance.is_maintenance_profile(profile, tools, hub_root=hub))
        self.assertTrue(maintenance.is_maintenance_profile(profile, tools, "apply", hub_root=hub))
        self.assertFalse(maintenance.is_maintenance_profile(profile, tools, "check", hub_root=hub))
        self.assertFalse(maintenance.is_maintenance_profile(profile, tools / "elsewhere", hub_root=hub))
        self.assertFalse(maintenance.is_maintenance_profile(profile, tools, hub_root=hub / "elsewhere"))

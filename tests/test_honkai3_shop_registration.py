from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from core.automas_backend import AutoMasProfile
from scripts import register_honkai3_shop_fix as binding


class Honkai3ShopRegistrationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.hub = Path(directory.name).resolve() / "Hub's [测试]"
        self.tools = self.hub.parent / "Daily Tools"
        self.port = 36500
        self.python = self.hub / ".venv/Scripts/python.exe"
        module = self.hub / "core/maabbb_elysian.py"
        for path in (self.python, module):
            path.parent.mkdir(parents=True)
            path.touch()

        self.first = AutoMasProfile(str(uuid4()), "崩坏3 官方服")
        self.second = AutoMasProfile(str(uuid4()), "崩坏3 B服")
        self.account = str(uuid4())
        self.custom_account = str(uuid4())
        self.extra_account = str(uuid4())
        self.users = {
            self.first.script_id: {self.account: {"Info": {"Name": "离子键", "Status": True, "Resource": "JP"}}},
            self.second.script_id: {self.extra_account: {"Info": {"Name": "备用账号", "Status": False}}},
        }
        self.requests = []
        self.messages = []
        self.discover = self.enterContext(patch.object(binding, "discover_automas", return_value={
            "honkai3": (self.first, self.second),
        }))
        self.enterContext(patch.object(binding, "_request", side_effect=self.request))

    def request(self, port, url, payload):
        self.assertEqual(port, self.port)
        self.requests.append((url, payload))
        reply = {"code": 200, "status": "success"}
        users = self.users[payload["scriptId"]]
        if url == "/api/scripts/user/get":
            return {**reply, "data": users}
        self.assertEqual(url, "/api/scripts/user/update")
        users[payload["userId"]]["Info"].update(payload["data"]["Info"])
        return reply

    def register(self, **options):
        return binding.register(self.tools, self.port, hub_root=self.hub, log=self.messages.append, **options)

    def launcher(self, profile):
        return self.tools / "honkai3-automas" / f"elysian-shop-{profile.script_id}.ps1"

    def test_binds_each_account_and_is_idempotent(self):
        self.assertTrue(self.register())
        self.discover.assert_called_once_with(self.port, ("honkai3",))
        updated = self.users[self.first.script_id][self.account]["Info"]
        self.assertEqual(updated, {
            "Name": "离子键", "Status": True, "Resource": "JP", "IfScriptBeforeTask": True,
            "ScriptBeforeTask": str(self.launcher(self.first)),
        })
        extra = self.users[self.second.script_id][self.extra_account]["Info"]
        self.assertFalse(extra["Status"])
        self.assertEqual(extra["ScriptBeforeTask"], str(self.launcher(self.second)))
        for profile in (self.first, self.second):
            launcher = self.launcher(profile)
            self.assertTrue(launcher.read_bytes().startswith(b"\xef\xbb\xbf"))
            content = launcher.read_text(encoding="utf-8-sig")
            quoted_hub = str(self.hub).replace("'", "''")
            quoted_python = str(self.python).replace("'", "''")
            self.assertIn(f"Set-Location -LiteralPath '{quoted_hub}'", content)
            self.assertIn(f"& '{quoted_python}' -X utf8 -m core.maabbb_elysian", content)
            self.assertIn(f"--automas-port {self.port} --script-id '{profile.script_id}'", content)
            self.assertIn("exit $LASTEXITCODE", content)
            self.assertTrue(any(profile.name in line and str(launcher) in line for line in self.messages))

        launcher = self.launcher(self.first)
        timestamp = launcher.stat().st_mtime_ns
        self.requests.clear()
        self.assertTrue(self.register())
        self.assertEqual([url for url, _ in self.requests], ["/api/scripts/user/get"] * 2)
        self.assertEqual(launcher.stat().st_mtime_ns, timestamp)

    def test_preserves_disabled_custom_hook_and_binds_only_requested_profile(self):
        custom = {"Name": "已有脚本", "IfScriptBeforeTask": False, "ScriptBeforeTask": r"D:\before.ps1"}
        self.users[self.first.script_id][self.custom_account] = {"Info": custom.copy()}
        self.assertFalse(self.register(script_id=self.first.script_id))
        self.assertEqual(self.users[self.first.script_id][self.custom_account]["Info"], custom)
        self.assertTrue(any("已有脚本" in line and "跳过绑定" in line for line in self.messages))
        self.assertEqual([payload["userId"] for url, payload in self.requests if url.endswith("/update")], [self.account])
        self.assertFalse(self.launcher(self.second).exists())

    def test_rejects_unowned_file_at_launcher_path(self):
        launcher = self.launcher(self.first)
        launcher.parent.mkdir(parents=True)
        launcher.write_text("Write-Output 'custom'\n", encoding="utf-8")
        info = self.users[self.first.script_id][self.account]["Info"]
        info.update({"IfScriptBeforeTask": False, "ScriptBeforeTask": str(launcher)})
        with self.assertRaisesRegex(ValueError, "已被其他文件使用"):
            self.register(script_id=self.first.script_id)
        self.assertEqual(launcher.read_text(encoding="utf-8"), "Write-Output 'custom'\n")
        self.assertFalse(info["IfScriptBeforeTask"])
        self.assertEqual([url for url, _ in self.requests], ["/api/scripts/user/get"])

    def test_missing_or_empty_profile_requires_existing_account(self):
        with self.assertRaisesRegex(ValueError, "未找到匹配"):
            self.register(script_id=str(uuid4()))
        self.assertEqual(self.requests, [])
        self.users[self.first.script_id].clear()
        self.assertFalse(self.register(script_id=self.first.script_id))
        self.assertTrue(any("尚未配置账号" in line for line in self.messages))
        self.assertFalse(self.launcher(self.first).exists())

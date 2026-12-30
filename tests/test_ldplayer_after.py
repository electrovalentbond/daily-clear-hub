import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from core import maintenance, maintenance_ldplayer as binding
from scripts import ldplayer_after as guard


ROOT = Path(__file__).resolve().parents[1]


class IdleServerTests(unittest.TestCase):
    def setUp(self):
        self.ps = Mock()
        self.ps.Process.return_value.username.return_value = "me"
        self.path = Path("ldplayer9box/Ld9BoxSVC.exe")
        self.enterContext(patch.object(guard, "registered_server", return_value=self.path))
        self.server = Mock(info={"name": "Ld9BoxSVC.exe"}, pid=11)
        self.server.create_time.return_value = 12.5
        self.server.exe.return_value = str(self.path)
        self.server.username.return_value = "me"
        self.server.is_running.return_value = True
        self.vm = Mock(info={"name": "Ld9BoxHeadless.exe"}, pid=22)
        self.sleep = Mock()

    def check(self):
        return guard.release_when_idle(self.ps, (11, 12.5), sleep=self.sleep)

    def test_secure_system_blank_name_does_not_block_idle_release(self):
        system = Mock(pid=236, info={"name": ""})
        self.ps.process_iter.return_value = [system, self.server]
        with patch.object(guard, "windows_names", return_value={236: "Secure System"}):
            self.assertIn("已释放", self.check())
        self.server.terminate.assert_called_once()

    def test_blank_names_are_resolved_before_deciding_idle(self):
        self.vm.info["name"] = None
        self.server.info["name"] = ""
        self.ps.process_iter.return_value = [self.server, self.vm]
        with patch.object(guard, "windows_names", return_value={11: guard.SERVICE, 22: guard.VM}) as names:
            self.assertEqual(guard.snapshot(self.ps), ({(22, guard.VM)}, [self.server]))
            names.assert_called_once()
        with patch.object(guard, "windows_names", return_value={11: guard.SERVICE}):
            with self.assertRaisesRegex(RuntimeError, "PID 22"):
                self.check()
            self.vm.is_running.return_value = False
            self.assertEqual(guard.snapshot(self.ps), (set(), [self.server]))
        self.server.terminate.assert_not_called()

    def test_waits_for_last_vm_and_grace_period(self):
        self.ps.process_iter.side_effect = [[self.server, self.vm]] * 3 + [[self.server]] * 8
        self.assertIn("已释放", self.check())
        self.assertEqual(self.sleep.call_count, 9)
        self.server.terminate.assert_called_once()
        self.server.wait.assert_called_once_with(timeout=10)
        self.vm.terminate.assert_not_called()

    def test_never_terminates_service_with_any_instance_or_launch_in_progress(self):
        for name in ("Ld9BoxHeadless.exe", "dnplayer.exe", "ldconsole.exe", "dnconsole.exe", "VBoxManage.exe"):
            with self.subTest(name=name):
                self.vm.info["name"] = name
                self.ps.process_iter.return_value = [self.server, self.vm]
                self.assertIn("仍有", self.check())
        self.server.terminate.assert_not_called()

    def test_restart_during_idle_or_final_recheck_cancels(self):
        for n in (2, 7):
            self.ps.process_iter.side_effect = [[self.server]] * n + [[self.server, self.vm]]
            self.assertIn("取消", self.check())
        self.server.terminate.assert_not_called()

    def test_exited_or_replaced_service_and_unverified_identity_are_ignored(self):
        self.ps.process_iter.return_value = []
        self.check()
        self.ps.process_iter.return_value = [self.server]
        self.server.create_time.return_value = 999
        self.check()
        self.server.create_time.return_value = 12.5
        self.server.username.return_value = "other"
        self.check()
        self.server.username.return_value = "me"
        self.server.exe.return_value = "elsewhere/Ld9BoxSVC.exe"
        self.check()
        self.server.terminate.assert_not_called()

    def test_hook_starts_nonblocking_watcher_with_original_identity(self):
        self.ps.process_iter.return_value = [self.server, self.vm]
        with (patch.dict(sys.modules, {"psutil": self.ps}),
              patch.object(sys, "platform", "win32"), patch.object(sys, "argv", ["script"]),
              patch.object(guard.subprocess, "CREATE_NO_WINDOW", 1, create=True),
              patch.object(guard.subprocess, "Popen") as launch):
            guard.main()
        self.assertEqual(launch.call_args.args[0][-3:], ["--watch", "11", "12.5"])
        self.assertEqual(launch.call_args.kwargs["stdout"], guard.subprocess.DEVNULL)
        self.server.terminate.assert_not_called()


class RegistrationTests(unittest.TestCase):
    def test_selects_only_active_ldplayer_slot(self):
        info = {"Type": "emulator2", "Slots": json.dumps([
            {"slot": 0, "pathId": "a"}, {"slot": "1", "pathId": "b"},
            {"slot": "2", "pathId": "a", "state": "tombstone"}]),
            "Paths": json.dumps([{"pathId": "a", "type": "ldplayer"}, {"pathId": "b", "type": "mumu"}])}
        self.assertTrue(binding.is_ldplayer(info, "0"))
        for index in ("1", "2", "3", "-"):
            self.assertFalse(binding.is_ldplayer(info, index))
        self.assertFalse(binding.is_ldplayer({"Type": "general"}, "0"))

    def test_update_binds_both_games_once_and_preserves_other_hooks(self):
        hook = ROOT / "scripts" / "ldplayer-after.ps1"
        for game in ("bhxy2", "pcr"):
            script, device, user, other, disabled = [str(uuid4()) for _ in range(5)]
            users = {user: {"Info": {}}, other: {"Info": {"ScriptAfterTask": "custom.ps1"}},
                     disabled: {"Info": {"ScriptAfterTask": str(hook), "IfScriptAfterTask": False}}}
            updates = []

            def request(port, endpoint, payload):
                data = {
                    "/api/scripts/get": {script: {"Emulator": {"Id": device, "Index": "0"}}},
                    "/api/emulator/get": {device: {"Info": {"Type": "ldplayer"}}},
                    "/api/scripts/user/get": users,
                }
                if endpoint == "/api/scripts/user/update":
                    updates.append(payload)
                    users[payload["userId"]] = payload["data"]
                    return {"code": 200, "status": "success"}
                return {"code": 200, "status": "success", "data": data[endpoint]}

            with (tempfile.TemporaryDirectory() as tmp, patch.object(binding, "_request", side_effect=request),
                  patch.object(maintenance, "ensure_profiles_idle"), patch.object(maintenance, "sync_source"),
                  patch.object(maintenance, "install_hub_game", return_value={"source": tmp}),
                  patch.object(binding.subprocess, "run", return_value=Mock(returncode=0, stdout="ok")) as recover):
                (Path(tmp) / "interface.json").write_text("{}")
                target = maintenance.Target(game, script, game, "hub")
                for _ in range(2):
                    maintenance.apply_hub(ROOT, Path(tmp), 36163, [target], {}, Mock())
            self.assertEqual(updates, [{"scriptId": script, "userId": user, "data": {"Info": {
                "ScriptAfterTask": str(hook), "IfScriptAfterTask": True}}}])
            self.assertEqual(recover.call_count, 2)
            self.assertEqual(recover.call_args.args[0][-1], "--recover")

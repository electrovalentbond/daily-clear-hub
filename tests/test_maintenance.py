import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from core import maintenance
from core.maintenance_mas import UpdateReport


HUB = Path("/hub")
TOOLS = Path("/tools")
HUB_SHA = "a" * 40
UPSTREAM_SHA = "b" * 40


class MaintenanceTest(unittest.TestCase):
    def test_discovery_reports_original_and_hub_projects_under_their_own_routes(self):
        profiles = [
            ("MaaFWConfig", "h3", {"Info": {"Name": "崩坏 3"}}),
            ("MaaFWConfig", "pcr", {"Info": {"Name": "PCR"}, "Embedded": {"FollowSource": True}}),
            ("MaaFWConfig", "dod", {"Info": {"Name": "学园偶像大师"}}),
            ("HSRConfig", "hsr", {"Info": {"Name": "星铁", "M7APath": "/three"}}),
            ("BetterGIConfig", "bgi", {"Info": {"Name": "原神", "RootPath": "/bgi"}}),
            ("ZzzOdConfig", "zzz", {"Info": {"Name": "绝区零", "RootPath": "/zzz"}}),
        ]
        project = {
            "h3": {"github": "https://github.com/miaojiuqing/Maa_bbb", "version": "v1.13.22"},
            "pcr": {"name": "DailyClearPcr", "version": "1.4.0"},
            "dod": {"name": "DailyClearHubUuGakumas", "version": "v1.5.4"},
        }
        source = {"h3": "/tools/Maa_bbb-v1.13.22", "pcr": "/tools/pcr-automas", "dod": "/tools/MaaGakumasu-v1.5.4-UU"}
        with (
            patch.object(maintenance, "_check_health"),
            patch.object(maintenance, "read_profiles", return_value=profiles),
            patch.object(maintenance, "_request", side_effect=lambda port, path, data, timeout:
                         {"code": 200, "data": {"project": project[data["scriptId"]]}}),
            patch.object(maintenance, "source_status", side_effect=lambda port, uid: {"sourcePath": source[uid]}),
            patch.object(maintenance, "read_json", return_value={"pcr_root": "/tools/pcr-script"}),
            patch.object(maintenance, "git_value", return_value=HUB_SHA),
        ):
            targets = maintenance.discover(36163, TOOLS)
        self.assertEqual([target.mode for target in targets], ["mfw", "hub", "hub", "hsr", "bettergi", "zzz"])
        self.assertTrue(targets[2].with_uu)
        self.assertFalse(targets[-1].view()["selectable"])
        self.assertEqual(targets[3].id, "starrail:hsr:M7A")

    def test_check_reports_local_and_remote_revisions_without_mutating(self):
        targets = [
            maintenance.Target("pcr", "pcr", "公主连结", "hub", HUB_SHA),
            maintenance.Target("honkai3", "h3", "崩坏 3", "mfw"),
        ]
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=targets),
            patch.object(maintenance, "git_value", return_value=HUB_SHA),
            patch.object(maintenance, "curl", return_value=json.dumps({"sha": UPSTREAM_SHA}).encode()),
            patch.object(maintenance, "mfw_update", return_value=UpdateReport("1.0", "1.1", True, False)) as update,
            patch.object(maintenance, "set_update_proxy") as proxy,
            patch.object(maintenance, "pull_hub") as pull,
        ):
            self.assertTrue(maintenance.operate("check", 36163, TOOLS, HUB, {"proxy": "http://127.0.0.1:7890"}, log))
        proxy.assert_not_called()
        pull.assert_not_called()
        update.assert_called_once_with(36163, "h3", False, log)
        report = "\n".join(item.args[0] for item in log.call_args_list)
        self.assertIn("Daily Clear Hub", report)
        self.assertIn("本机 aaaaaaaaaaaa → 上游 bbbbbbbbbbbb", report)
        self.assertIn("本机 1.0 → 上游 1.1", report)

    def test_apply_limits_updates_to_selected_profiles_and_uses_proxy(self):
        honkai = maintenance.Target("honkai3", "h3", "崩坏 3", "mfw")
        starrail = maintenance.Target("starrail", "hz", "星铁", "hsr", engine="M7A")
        proxy = "http://127.0.0.1:7890"
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=[honkai, starrail]),
            patch.object(maintenance, "set_update_proxy") as set_proxy,
            patch.object(maintenance, "hsr_update", return_value=UpdateReport("1.1", "1.1", False, True)) as apply,
            patch.object(maintenance, "mfw_update") as mfw,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB, {"selected": [starrail.id], "proxy": proxy}, log))
        set_proxy.assert_called_once_with(36163, starrail, proxy)
        apply.assert_called_once_with(36163, "hz", "M7A", True, log)
        mfw.assert_not_called()

    def test_apply_rejects_new_or_check_only_entries_saved_in_old_config(self):
        target = maintenance.Target("zzz", "id", "绝区零", "zzz")
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "default_proxy", return_value=""),
            patch.object(maintenance, "mfw_update") as update,
            patch.object(maintenance, "pull_hub") as pull,
        ):
            self.assertFalse(maintenance.operate("apply", 36163, TOOLS, HUB, {"selected": [target.id]}, Mock()))
        update.assert_not_called()
        pull.assert_not_called()

    def test_hub_updates_pull_once_and_sync_both_selected_variants(self):
        standard = maintenance.Target("gakumas", "gaka", "学园偶像大师", "hub")
        uu = maintenance.Target("gakumas", "gaka-uu", "学园偶像大师（UU）", "hub", with_uu=True)
        pcr = maintenance.Target("pcr", "pcr", "PCR", "hub")
        proxy = "http://127.0.0.1:7890"
        with (
            patch.object(maintenance, "discover", return_value=[standard, uu, pcr]),
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch.object(maintenance, "pull_hub") as pull,
            patch.object(maintenance, "apply_hub") as apply,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"selected": [standard.id, uu.id, pcr.id], "proxy": proxy}, Mock()))
        pull.assert_called_once()
        idle.assert_called_once_with(36163, {"gaka", "gaka-uu", "pcr"})
        self.assertEqual([item.args[3] for item in apply.call_args_list], [[standard, uu], [pcr]])
        self.assertEqual(apply.call_args.args[4]["HTTPS_PROXY"], proxy)

    def test_hub_update_keeps_ids_when_retargeting_managed_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = root / "MaaGakumasu-v1.5.4"
            new = root / "MaaGakumasu-v1.5.5"
            same = root / "MaaGakumasu-v1.5.4-UU"
            for path in (new, same):
                path.mkdir()
                (path / "interface.json").touch()
            targets = [
                maintenance.Target("gakumas", "regular", "普通", "hub", source=current, follow=True),
                maintenance.Target("gakumas", "variant", "UU", "hub", source=same, follow=True, with_uu=True),
            ]

            def process(command, **kwargs):
                result = Path(command[command.index("-ResultFile") + 1])
                result.write_text(json.dumps({"gakumas": {"source": str(new), "uu": str(same)}}))
                self.assertIn("-WithUu", command)
                return Mock(returncode=0)

            with (
                patch.object(maintenance, "ensure_profiles_idle") as idle,
                patch.object(maintenance.subprocess, "run", side_effect=process),
                patch.object(maintenance, "sync_source") as sync,
            ):
                maintenance.apply_hub(HUB, root, 36163, targets, {}, Mock())
            idle.assert_called_once_with(36163, {"regular", "variant"})
            self.assertEqual(sync.call_args_list, [call(36163, "regular", new), call(36163, "variant", None)])


if __name__ == "__main__":
    unittest.main()

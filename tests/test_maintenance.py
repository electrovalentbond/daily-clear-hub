import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from core import maintenance
from scripts.check_upstream import check as check_layout
from core.maintenance_mas import UpdateReport


HUB = Path("/hub")
TOOLS = Path("/tools").absolute()
HUB_SHA = "a" * 40
UPSTREAM_SHA = "b" * 40


def release(game, tag):
    name = maintenance._HUB_ASSETS[game](tag)
    url = f"https://github.com/{maintenance.REPOSITORIES[game]}/releases/download/{tag}/{name}"
    return {"tag_name": tag, "assets": [{"name": name, "browser_download_url": url,
                                       "size": 123, "digest": "sha256:" + "a" * 64}]}


class MaintenanceTest(unittest.TestCase):
    def test_resumed_maintenance_skips_pull_and_installs_exactly_once(self):
        target = maintenance.Target("pcr", "pcr", "PCR", "hub")
        config = {"selected": [target.id], "proxy": "http://127.0.0.1:7890"}
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch.object(maintenance, "pull_hub") as pull,
            patch.object(maintenance, "apply_hub", return_value=HUB_SHA) as install,
            patch.object(maintenance, "curl", return_value=json.dumps({"sha": HUB_SHA}).encode()),
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB, config, Mock(), pulled=True))
        idle.assert_called_once_with(36163, {"pcr"})
        pull.assert_not_called()
        install.assert_called_once()

    def test_fast_forward_reloads_before_any_selected_update(self):
        targets = [maintenance.Target("honkai3", "h3", "崩坏3", "maabbb"),
                   maintenance.Target("pcr", "pcr", "PCR", "hub")]
        config = {"selected": [t.id for t in targets], "proxy": "http://127.0.0.1:7890"}
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=targets),
            patch.object(maintenance, "ensure_profiles_idle"),
            patch.object(maintenance, "pull_hub", return_value=True),
            patch.object(maintenance, "resume_updated_hub", return_value=False) as resume,
            patch.object(maintenance, "apply_hub") as install,
            patch.object(maintenance, "curl") as fetch,
        ):
            self.assertFalse(maintenance.operate("apply", 36163, TOOLS, HUB, config, log))
        resume.assert_called_once_with(36163, TOOLS, HUB, config, log)
        install.assert_not_called()
        fetch.assert_not_called()

    def test_endfield_mirror_network_failure_only_falls_back_on_stable(self):
        error = "AUTO-MAS 更新项目：MFW 项目更新失败: MirrorChyan update check failed: All connection attempts failed"
        project = {"name": "MaaEnd", "version": "v3.5.0", "github": "https://github.com/MaaEnd/MaaEnd"}
        for channel, failure, expected in (
            ("stable", ValueError(error), True),
            ("stable", UpdateReport("v3.5.0", "", False, False, error), True),
            ("beta", ValueError(error), False),
            ("stable", ValueError("MirrorChyan update check failed: invalid CDK"), False),
            ("stable", maintenance._ApiUnavailable(error), False),
        ):
            with (
                self.subTest(channel=channel, failure=failure),
                patch.object(maintenance, "preview_mfw_project", return_value=project),
                patch.object(maintenance, "source_status", return_value={}),
                patch.object(maintenance, "set_update_proxy"),
                patch.object(maintenance, "mfw_update", side_effect=[failure]),
                patch.object(maintenance.platform, "machine", return_value="AMD64"),
                patch.object(maintenance, "public_latest_release") as public,
                patch.object(maintenance, "maaend_release", return_value=Mock(tag="v3.5.0")),
                patch.object(maintenance, "sync_source") as sync,
            ):
                profile = {"Update": {"Source": "MirrorChyan", "Channel": channel}}
                target = maintenance.mfw_target(36163, "end", profile, "终末地", TOOLS)
                with patch.object(maintenance, "discover", return_value=[target]):
                    result = maintenance.operate("apply", 36163, TOOLS, HUB,
                                                 {"selected": [target.id], "proxy": "http://127.0.0.1:7890"}, Mock())
                self.assertEqual(result, expected)
                self.assertEqual(public.called, expected)
                sync.assert_not_called()

    def test_discovery_reports_original_and_hub_projects_under_their_own_routes(self):
        profiles = [
            ("MaaFWConfig", "h3", {"Info": {"Name": "崩坏 3"}}),
            ("MaaFWConfig", "pcr", {"Info": {"Name": "PCR"}, "Embedded": {"FollowSource": True}}),
            ("MaaFWConfig", "dod", {"Info": {"Name": "学园偶像大师"}}),
            ("HSRConfig", "hsr", {"Info": {"Name": "星铁", "M7APath": str(TOOLS / "three")}}),
            ("BetterGIConfig", "bgi", {"Info": {"Name": "原神", "RootPath": str(TOOLS / "bgi")}}),
            ("ZzzOdConfig", "zzz", {"Info": {"Name": "绝区零", "RootPath": str(TOOLS / "zzz")}}),
        ]
        project = {
            "h3": {"github": "https://github.com/miaojiuqing/Maa_bbb", "version": "v1.13.22"},
            "pcr": {"name": "DailyClearPcr", "version": "1.4.0"},
            "dod": {"name": "DailyClearHubUuGakumas", "version": "v1.5.4"},
        }
        source = {"h3": str(TOOLS / "Maa_bbb-v1.13.22"), "pcr": str(TOOLS / "pcr-automas"), "dod": str(TOOLS / "MaaGakumasu-v1.5.4-UU")}
        with (
            patch.object(maintenance, "_check_health"),
            patch.object(maintenance, "read_profiles", return_value=profiles),
            patch.object(maintenance, "_request", side_effect=lambda port, path, data, timeout:
                         {"code": 200, "data": {"project": project[data["scriptId"]]}}),
            patch.object(maintenance, "source_status", side_effect=lambda port, uid: {"sourcePath": source[uid]}),
            patch.object(maintenance, "read_json", return_value={"pcr_root": str(TOOLS / "pcr-script")}),
            patch.object(maintenance, "git_value", return_value=HUB_SHA),
        ):
            targets = maintenance.discover(36163, TOOLS)
        self.assertEqual([target.mode for target in targets], ["maabbb", "hub", "hub", "hsr", "bettergi", "zzz"])
        self.assertEqual(targets[1].current, "d1eb2120599a5bc42ce934657f7788e1a8f0bfc3")
        self.assertTrue(targets[2].with_uu)
        self.assertFalse(targets[-1].view()["selectable"])
        self.assertEqual(targets[3].id, "starrail:hsr:M7A")

    def test_maabbb_follow_source_and_source_form_remain_selectable(self):
        project = {"github": "https://github.com/miaojiuqing/MAA_bbb", "version": "v1.13.22"}
        for follow, source_form, channel in ((True, False, ""), (False, True, "stable")):
            with (
                self.subTest(follow=follow, source_form=source_form),
                patch.object(maintenance, "preview_mfw_project", return_value=project),
                patch.object(maintenance, "source_status", return_value={"sourceForm": source_form}),
            ):
                target = maintenance.mfw_target(36163, "h3", {"Embedded": {"FollowSource": follow}}, "崩坏 3", TOOLS)
                self.assertTrue(target.view()["selectable"])
                self.assertTrue(target.follow)
                self.assertEqual(target.mode, "maabbb")
                self.assertEqual(target.import_channel, channel)

    def test_maabbb_check_reports_conflict_with_versions_and_diff_without_importing(self):
        target = maintenance.Target("honkai3", "h3", "崩坏 3", "maabbb", "v1.13.22", follow=True)
        log = Mock()
        primer = ValueError("补丁文件 agent/custom/action/ElysianRun.py\n@@ -22,1 +22,1 @@\n- 原有逻辑\n+ 上游逻辑")
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "maabbb_release", return_value=Mock(tag="v1.13.24")),
            patch.object(maintenance, "curl", side_effect=[b"{}", b"source"]) as fetch,
            patch.object(maintenance, "maabbb_copy_file", return_value=TOOLS / "ElysianRun.py"),
            patch.object(maintenance, "check_maabbb_patch", side_effect=primer),
            patch.object(maintenance, "prepare_maabbb_release") as prepare,
            patch.object(maintenance, "sync_source") as sync,
        ):
            self.assertFalse(maintenance.operate("check", 36163, TOOLS, HUB, {"proxy": "http://127.0.0.1:7890"}, log))
        self.assertIn("/v1.13.24/agent/custom/action/ElysianRun.py", fetch.call_args.args[0])
        self.assertEqual(fetch.call_args.args[1]["HTTPS_PROXY"], "http://127.0.0.1:7890")
        report = "\n".join(call.args[0] for call in log.call_args_list)
        self.assertIn("v1.13.22 → GitHub v1.13.24", report)
        self.assertIn("@@ -22,1 +22,1 @@", report)
        prepare.assert_not_called()
        sync.assert_not_called()

    def test_maabbb_apply_imports_verified_archive_into_same_follow_source_profile(self):
        target = maintenance.Target("honkai3", "h3", "崩坏 3", "maabbb", "v1.13.22", follow=True)
        new_source = TOOLS / "Maa_bbb-v1.13.24"
        old_file = TOOLS / "copy" / maintenance.MAA_BBB_PATCH_FILE
        staged_file = TOOLS / "staged.py"
        release = Mock(tag="v1.13.24")
        log = Mock()

        def stage(asset, root, download, verify, logger):
            self.assertIs(asset, release)
            self.assertEqual(root, TOOLS)
            download("https://github.com/archive.zip", TOOLS / "archive.zip")
            verify(staged_file)
            return new_source

        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "maabbb_release", return_value=release),
            patch.object(maintenance, "curl", side_effect=[b"{}", b"tag", b""]) as fetch,
            patch.object(maintenance, "preview_mfw_project", side_effect=[{"version": "v1.13.22"}, {"version": "1.13.24"}]),
            patch.object(maintenance, "maabbb_copy_file", return_value=old_file),
            patch.object(maintenance, "check_maabbb_patch") as verify,
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch.object(maintenance, "prepare_maabbb_release", side_effect=stage),
            patch.object(maintenance, "sync_source") as sync,
            patch.object(maintenance, "mfw_update") as native,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"proxy": "http://127.0.0.1:7890", "selected": [target.id]}, log))
        self.assertEqual(fetch.call_args.kwargs, {"destination": TOOLS / "archive.zip"})
        self.assertEqual(fetch.call_args.args[1]["HTTPS_PROXY"], "http://127.0.0.1:7890")
        self.assertIn(call(old_file, staged_file), verify.call_args_list)
        self.assertIn(call(old_file, new_source / maintenance.MAA_BBB_PATCH_FILE), verify.call_args_list)
        self.assertEqual(verify.call_args, call(new_source / maintenance.MAA_BBB_PATCH_FILE, old_file))
        self.assertEqual(idle.call_count, 2)
        sync.assert_called_once_with(36163, "h3", new_source)
        native.assert_not_called()

    def test_maabbb_archive_conflict_does_not_call_reimport(self):
        target = maintenance.Target("honkai3", "h3", "崩坏 3", "maabbb", "v1.13.22")
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "maabbb_release", return_value=Mock(tag="v1.13.24")),
            patch.object(maintenance, "curl", side_effect=[b"{}", b"tag"]),
            patch.object(maintenance, "ensure_profiles_idle"),
            patch.object(maintenance, "maabbb_copy_file", return_value=TOOLS / "ElysianRun.py"),
            patch.object(maintenance, "check_maabbb_patch", side_effect=[None, ValueError("压缩包中的补丁文件有变化")]),
            patch.object(maintenance, "prepare_maabbb_release", side_effect=lambda _r, _p, _d, verify, _l: verify(TOOLS / "stage.py")),
            patch.object(maintenance, "sync_source") as sync,
        ):
            self.assertFalse(maintenance.operate("apply", 36163, TOOLS, HUB,
                             {"proxy": "http://127.0.0.1:7890", "selected": [target.id]}, log))
        self.assertTrue(any("压缩包中的补丁文件有变化" in row.args[0] for row in log.call_args_list))
        sync.assert_not_called()

    def test_rest_rate_limit_uses_official_release_pages_for_both_selected_games(self):
        targets = [maintenance.Target("honkai3", "h3", "崩坏 3", "maabbb", "v1.13.22"),
                   maintenance.Target("genshin", "bgi", "原神", "bettergi", source=TOOLS / "BetterGI")]
        log = Mock()
        proxy = "http://127.0.0.1:7890"
        denied = maintenance.UpdateHttpError(
            "https://api.github.com/repos/miaojiuqing/Maa_bbb/releases/latest", 22, 403, 200,
            {"x-ratelimit-remaining": "0"},
        )

        def fallback(repo, asset_name, fetch, head):
            tag = "v1.13.24" if repo.endswith("Maa_bbb") else "0.68.0"
            self.assertEqual(fetch(f"https://github.com/{repo}/releases/latest"), b"official page")
            self.assertEqual(head(f"https://github.com/{repo}/releases/download/{tag}/{asset_name(tag)}"), b"headers")
            return {"tag_name": tag}

        with (
            patch.object(maintenance, "discover", return_value=targets),
            patch.object(maintenance, "curl", side_effect=[denied, b"official page", b"headers", b"official page", b"headers"]) as fetch,
            patch.object(maintenance, "public_latest_release", side_effect=fallback) as public,
            patch.object(maintenance, "maabbb_release", return_value=Mock(tag="v1.13.24")) as read_release,
            patch.object(maintenance, "maintain_maabbb") as maa,
            patch.object(maintenance, "ensure_profiles_idle"),
            patch.object(maintenance, "update_bettergi", return_value="0.68.0") as bgi,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"proxy": proxy, "selected": [target.id for target in targets]}, log))
        self.assertEqual([item.args[0] for item in public.call_args_list],
                         ["miaojiuqing/Maa_bbb", "babalae/better-genshin-impact"])
        self.assertEqual(sum(item.args[0].startswith("https://api.github.com/") for item in fetch.call_args_list), 1)
        self.assertTrue(all(item.args[1]["HTTPS_PROXY"] == proxy for item in fetch.call_args_list))
        self.assertTrue(any("HTTP 403" in item.args[0] for item in log.call_args_list))
        read_release.assert_called_once_with({"tag_name": "v1.13.24"})
        maa.assert_called_once()
        self.assertEqual(bgi.call_args.args[1], {"tag_name": "0.68.0"})

    def test_proxy_authentication_failure_is_reported_without_falling_back(self):
        target = maintenance.Target("genshin", "bgi", "原神", "bettergi", source=TOOLS / "BetterGI")
        log = Mock()
        denied = maintenance.UpdateHttpError(
            "https://api.github.com/repos/babalae/better-genshin-impact/releases/latest", 56, 0, 407, {},
        )
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "curl", side_effect=denied),
            patch.object(maintenance, "public_latest_release") as fallback,
            patch.object(maintenance, "ensure_profiles_idle"),
            patch.object(maintenance, "update_bettergi") as bgi,
        ):
            self.assertFalse(maintenance.operate("apply", 36163, TOOLS, HUB,
                             {"proxy": "http://127.0.0.1:7890", "selected": [target.id]}, log))
        self.assertTrue(any("代理 CONNECT 407" in item.args[0] for item in log.call_args_list))
        fallback.assert_not_called()
        bgi.assert_not_called()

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
        bh2 = maintenance.Target("bhxy2", "bh2", "崩坏 2", "hub", "0.3.6")
        targets = [standard, uu, pcr, bh2]
        proxy = "http://127.0.0.1:7890"
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=targets),
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch.object(maintenance, "pull_hub") as pull,
            patch.object(maintenance, "apply_hub", side_effect=["1.6.0", UPSTREAM_SHA, "0.3.9"]) as apply,
            patch.object(maintenance, "curl", side_effect=[
                json.dumps(release("gakumas", "v1.6.0")).encode(), json.dumps({"sha": UPSTREAM_SHA}).encode(),
                json.dumps(release("bhxy2", "v0.3.9")).encode(),
            ]) as fetch,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"selected": [target.id for target in targets], "proxy": proxy}, log))
        pull.assert_called_once()
        idle.assert_called_once_with(36163, {target.script_id for target in targets})
        self.assertEqual([item.args[3] for item in apply.call_args_list], [[standard, uu], [pcr], [bh2]])
        self.assertEqual(apply.call_args.args[4]["HTTPS_PROXY"], proxy)
        self.assertEqual(fetch.call_count, 3)
        self.assertTrue(all(item.args[1]["HTTPS_PROXY"] == proxy for item in fetch.call_args_list))
        self.assertEqual([item.args[-1] for item in apply.call_args_list],
                         [("v1.6.0", "a" * 64), (UPSTREAM_SHA, ""), ("v0.3.9", "a" * 64)])

    def test_gakumas_comparison_installs_from_hub_without_updating_the_regular_profile(self):
        regular = maintenance.Target("gakumas", "regular", "学偶", "hub", "v1.6.0")
        standard, uu = maintenance.comparison_targets()
        proxy = "http://127.0.0.1:7890"
        with (
            patch.object(maintenance, "discover", return_value=[regular]),
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch.object(maintenance, "pull_hub") as pull,
            patch.object(maintenance, "apply_hub") as apply,
            patch.object(maintenance, "apply_comparisons") as comparisons,
            patch.object(maintenance, "curl") as fetch,
        ):
            self.assertTrue(maintenance.operate(
                "apply", 36163, TOOLS, HUB, {"selected": [standard.id, uu.id], "proxy": proxy}, Mock(),
            ))
        idle.assert_called_once_with(36163, {"regular"})
        pull.assert_called_once()
        comparisons.assert_called_once()
        self.assertEqual(comparisons.call_args.args[3], [standard, uu])
        self.assertEqual(comparisons.call_args.args[4]["HTTPS_PROXY"], proxy)
        apply.assert_not_called()
        fetch.assert_not_called()

    def test_gakumas_comparison_passes_pinned_game_and_uu_variant_to_installer(self):
        _, target = maintenance.comparison_targets()
        source = TOOLS / "MaaGakumasu-compare-v1.5.4-UU"
        with (
            patch.object(maintenance, "read_profiles", return_value=[]) as profiles,
            patch.object(maintenance, "register_comparison", return_value="test-profile") as register,
            patch.object(maintenance, "install_hub_game", return_value={"uu": str(source)}) as install,
            patch.object(maintenance, "preview_mfw_project", return_value={
                "name": target.script_id, "version": "v1.5.4",
            }) as preview,
        ):
            log = Mock()
            maintenance.apply_comparisons(HUB, TOOLS, 36163, [target], {}, log)
        install.assert_called_once_with(HUB, TOOLS, 36163, "gakumas-154", True, {}, log)
        profiles.assert_called_once_with(36163)
        register.assert_called_once_with(36163, source, True, [])
        preview.assert_called_once_with(36163, "test-profile")

    def test_gakumas_comparison_project_is_outside_normal_update_discovery(self):
        standard, uu = maintenance.comparison_targets()
        for target in (standard, uu):
            with patch.object(maintenance, "preview_mfw_project", return_value={
                "name": target.script_id, "version": "v1.5.4",
            }):
                self.assertIsNone(maintenance.mfw_target(36163, "test-profile", {}, target.label, TOOLS))

    def test_network_error_is_not_a_compatibility_warning(self):
        target = maintenance.Target("bhxy2", "bh2", "崩坏 2", "hub", "0.3.6")
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "ensure_profiles_idle"),
            patch.object(maintenance, "pull_hub"),
            patch.object(maintenance, "apply_hub", return_value="0.3.9") as install,
            patch.object(maintenance, "curl", side_effect=ValueError("网络超时")),
        ):
            self.assertFalse(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"selected": [target.id], "proxy": "http://127.0.0.1:7890"}, log))
        install.assert_not_called()
        self.assertEqual(log.call_args_list[-2:], [
            call("崩坏 2 · 网络超时"),
            call("本轮开始更新结束，1 项无法完成"),
        ])

    def test_dotabyss_checks_only_hub_and_syncs_both_variants_without_upstream(self):
        hub = Path(__file__).resolve().parents[1]
        version = maintenance.hub_source_version("dotabyss", hub / "integrations" / "dotabyss-automas")
        self.assertTrue(version)
        config = {"proxy": "http://127.0.0.1:7890"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sources = {"source": root / "dotabyss-automas", "uu": root / "dotabyss-automas-UU"}
            targets = []
            for uid, path in sources.items():
                path.mkdir()
                (path / "interface.json").write_text(json.dumps({"version": version}))
                name = "DailyClearHubUuDotAbyss" if uid == "uu" else "DailyClearDotAbyss"
                with (
                    patch.object(maintenance, "preview_mfw_project", return_value={"name": name, "version": "1.9.0"}),
                    patch.object(maintenance, "source_status", return_value={"sourcePath": str(path)}),
                ):
                    target = maintenance.mfw_target(36163, uid, {}, "点渊", root)
                self.assertEqual((target.mode, target.current, target.with_uu), ("hub", "1.9.0", uid == "uu"))
                targets.append(target)
            config["selected"] = [t.id for t in targets]
            with (
                patch.object(maintenance, "discover", return_value=targets),
                patch.object(maintenance, "git_value", return_value=HUB_SHA),
                patch.object(maintenance, "ensure_profiles_idle"),
                patch.object(maintenance, "pull_hub", return_value=False) as pull,
                patch.object(maintenance, "curl", return_value=json.dumps({"sha": HUB_SHA}).encode()) as fetch,
                patch.object(maintenance, "install_hub_game", return_value={k: str(v) for k, v in sources.items()}) as install,
                patch.object(maintenance, "sync_source") as sync,
                patch.object(maintenance, "preview_mfw_project", return_value={"version": version}) as preview,
            ):
                self.assertTrue(maintenance.operate("check", 36163, root, hub, config, Mock()))
                self.assertTrue(maintenance.operate("apply", 36163, root, hub, config, Mock()))
                fetch.assert_called_once()
                self.assertIn(maintenance.HUB_REPO, fetch.call_args.args[0])
                pull.assert_called_once()
                install.assert_called_once()
                self.assertEqual(install.call_args.args[3:5], ("dotabyss", True))
                self.assertIsNone(install.call_args.args[-1])
                self.assertEqual(sync.call_args_list, [call(36163, k, v) for k, v in sources.items()])
                preview.return_value = {"version": "1.9.0"}
                self.assertFalse(maintenance.operate("apply", 36163, root, hub, config, Mock()))

    def test_hub_summary_falls_back_to_release_pages_and_git_after_rate_limit(self):
        targets = [
            maintenance.Target("bhxy2", "bh2", "崩坏 2", "hub"),
            maintenance.Target("pcr", "pcr", "公主连结", "hub"),
        ]
        proxy = "http://127.0.0.1:7890"
        denied = maintenance.UpdateHttpError(
            "https://api.github.com/repos/freeze-12/MaaBH2/releases/latest", 22, 403, 0,
            {"x-ratelimit-remaining": "0"},
        )
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=targets),
            patch.object(maintenance, "ensure_profiles_idle"),
            patch.object(maintenance, "pull_hub"),
            patch.object(maintenance, "apply_hub", side_effect=["0.3.9", UPSTREAM_SHA]) as install,
            patch.object(maintenance, "curl", side_effect=denied) as fetch,
            patch.object(maintenance, "public_latest_release", return_value=release("bhxy2", "v0.3.9")) as page,
            patch.object(maintenance.subprocess, "run", return_value=Mock(
                returncode=0, stdout=UPSTREAM_SHA.encode() + b"\tHEAD\n",
            )) as git,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"selected": [target.id for target in targets], "proxy": proxy}, log))
        fetch.assert_called_once()
        page.assert_called_once()
        self.assertEqual(git.call_args.args[0][-2:], ["https://github.com/Gibberer/pcr-script.git", "HEAD"])
        self.assertEqual(git.call_args.kwargs["env"]["HTTPS_PROXY"], proxy)
        self.assertEqual([item.args[-1] for item in install.call_args_list],
                         [("v0.3.9", "a" * 64), (UPSTREAM_SHA, "")])

    def test_nkas_uses_latest_official_full_package_and_blocks_downgrades(self):
        target = maintenance.Target("nikke", "n", "NKAS", "hub", "v1.2.1")
        for tag, allowed in [("v1.2.2", True), ("v1.2.0", False)]:
            with (
                patch.object(maintenance, "discover", return_value=[target]),
                patch.object(maintenance, "default_proxy", return_value=""),
                patch.object(maintenance, "ensure_profiles_idle"),
                patch.object(maintenance, "apply_hub", return_value=tag) as install,
                patch.object(maintenance, "curl", return_value=json.dumps(release("nikke", tag)).encode()),
            ):
                self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                               {"selected": [target.id]}, Mock(), pulled=True))
                self.assertEqual(install.called, allowed)
                if allowed:
                    self.assertEqual(install.call_args.args[-1], (tag, "a" * 64))

    def test_endfield_falls_back_to_verified_release_when_native_github_is_rate_limited(self):
        target = maintenance.Target("endfield", "end", "终末地", "mfw", "v3.4.0", github_stable=True)
        native = UpdateReport("v3.4.0", "v3.5.0", True, False,
                              "GitHub Release 查询失败: HTTP 403 API rate limit exceeded")
        proxy = "http://127.0.0.1:7890"
        source = TOOLS / "MaaEnd-v3.5.0"
        release = Mock(tag="v3.5.0")
        log = Mock()
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "set_update_proxy"),
            patch.object(maintenance, "mfw_update", return_value=native),
            patch.object(maintenance.os, "environ", {"PROCESSOR_ARCHITEW6432": "AMD64"}),
            patch.object(maintenance, "public_latest_release", return_value={"tag_name": release.tag}) as public,
            patch.object(maintenance, "maaend_release", return_value=release),
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch.object(maintenance, "prepare_maaend_release", return_value=source) as stage,
            patch.object(maintenance, "preview_mfw_project", side_effect=[{"version": "3.4.0"}, {"version": "3.5.0"}]),
            patch.object(maintenance, "sync_source") as sync,
        ):
            self.assertTrue(maintenance.operate("apply", 36163, TOOLS, HUB,
                            {"selected": [target.id], "proxy": proxy}, log))
        self.assertEqual(public.call_args.args[0], "MaaEnd/MaaEnd")
        self.assertEqual(idle.call_args_list, [call(36163, {"end"}), call(36163, {"end"})])
        self.assertEqual(stage.call_args.args[:2], (release, TOOLS))
        sync.assert_called_once_with(36163, "end", source)
        self.assertIn(call("终末地 · 本机 3.5.0 → 上游 v3.5.0 · 已更新"), log.call_args_list)

    def test_endfield_does_not_replace_a_non_github_or_beta_update_source(self):
        target = maintenance.Target("endfield", "end", "终末地", "mfw", "v3.4.0")
        native = UpdateReport("v3.4.0", "v3.5.0", True, False,
                              "GitHub Release 查询失败: HTTP 403 API rate limit exceeded")
        with (
            patch.object(maintenance, "discover", return_value=[target]),
            patch.object(maintenance, "set_update_proxy"),
            patch.object(maintenance, "mfw_update", return_value=native),
            patch.object(maintenance, "public_latest_release") as public,
        ):
            self.assertFalse(maintenance.operate("apply", 36163, TOOLS, HUB,
                             {"selected": [target.id], "proxy": "http://127.0.0.1:7890"}, Mock()))
        public.assert_not_called()

    def test_maintenance_restores_the_original_maaend_and_keeps_the_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            tools = Path(directory)
            old_source = tools / "MaaEnd-v3.5.0-Direct"
            source = tools / "MaaEnd-v3.5.0"
            source.mkdir()
            stock = {"name": "MaaEnd", "github": "https://github.com/MaaEnd/MaaEnd", "version": "v3.5.0"}
            legacy = {"name": maintenance.MAAEND_LEGACY_DIRECT_PROJECT, "version": "v3.5.0"}
            (source / "interface.json").write_text(json.dumps(stock), encoding="utf-8")
            with (
                patch.object(maintenance, "preview_mfw_project", side_effect=[legacy, stock]),
                patch.object(maintenance, "source_status", side_effect=[
                    {"sourcePath": str(old_source)}, {"sourcePath": str(source)},
                ]),
            ):
                before = maintenance.mfw_target(36163, "end", {}, "终末地", tools)
                after = maintenance.mfw_target(36163, "end", {}, "终末地", tools)
            self.assertEqual((before.mode, after.mode), ("hub", "mfw"))
            self.assertEqual(before.id, after.id)

            def install(command, **kwargs):
                self.assertEqual(command[command.index("-Games") + 1], "endfield")
                self.assertEqual(kwargs["env"]["HTTPS_PROXY"], "http://127.0.0.1:7890")
                result = Path(command[command.index("-ResultFile") + 1])
                result.write_text(json.dumps({"endfield": {"source": str(source)}}), encoding="utf-8")
                return Mock(returncode=0)

            log = Mock()
            with (
                patch.object(maintenance, "discover", return_value=[before]),
                patch.object(maintenance, "ensure_profiles_idle"),
                patch.object(maintenance, "pull_hub") as pull,
                patch.object(maintenance.subprocess, "run", side_effect=install),
                patch.object(maintenance, "sync_source") as sync,
                patch.object(maintenance, "preview_mfw_project", return_value=stock),
                patch.object(maintenance, "curl", return_value=b'{"tag_name":"v3.5.0"}'),
            ):
                config = {"selected": [before.id], "proxy": "http://127.0.0.1:7890"}
                self.assertTrue(maintenance.operate("apply", 36163, tools, HUB, config, log))
            pull.assert_called_once()
            sync.assert_called_once_with(36163, "end", source)
            self.assertIn(call("终末地 · 已恢复原版 MaaEnd v3.5.0"), log.call_args_list)

    def test_nkas_changed_scheduler_signature_is_incompatible(self):
        with tempfile.TemporaryDirectory() as temporary:
            entry = Path(temporary) / "main.py"
            entry.write_text(
                "class NikkeAutoScript:\n"
                "    def __init__(self, config_name): pass\n"
                "    def start(self): pass\n"
                "    def _loop(self): pass\n"
                "    def _post_action(self): pass\n"
                "    def get_next_task(self): pass\n"
                "    def run(self, command): pass\n"
            )
            with self.assertRaisesRegex(ValueError, "signature"):
                check_layout("nikke", entry, "v1.2.2")

    def test_mfw_rejects_wrong_package_version_before_patching(self):
        with tempfile.TemporaryDirectory() as temporary:
            entry = Path(temporary) / "interface.json"
            entry.write_text('{"name":"MaaBh2","version":"0.4.2"}')
            check_layout("bhxy2", entry, "v0.4.2")
            with self.assertRaisesRegex(ValueError, "version"):
                check_layout("bhxy2", entry, "v0.4.3")

    def test_only_layout_or_patch_conflicts_request_hub_changes_before_sync(self):
        target = maintenance.Target("bhxy2", "bh2", "崩坏 2", "hub", "0.4.1")
        for error, message in [(b"DCH_INCOMPATIBLE", "请先修改 Hub 适配后再更新"),
                               (b"SHA-256 mismatch", "校验失败"), (b"Download failed", "下载失败")]:
            with (
                self.subTest(error=error),
                patch.object(maintenance, "ensure_profiles_idle"),
                patch.object(maintenance.subprocess, "run", return_value=Mock(returncode=1, stderr=error)),
                patch.object(maintenance, "sync_source") as sync,
                self.assertRaisesRegex(ValueError, message),
            ):
                maintenance.apply_hub(HUB, TOOLS, 36163, [target], {}, Mock(), ("v0.4.2", "a" * 64))
            sync.assert_not_called()

    def test_hub_update_keeps_ids_when_retargeting_managed_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = root / "MaaGakumasu-v1.5.4"
            new = root / "MaaGakumasu-v1.5.5"
            same = root / "MaaGakumasu-v1.5.4-UU"
            for path in (new, same):
                path.mkdir()
            (new / "interface.json").write_text('{"version":"1.5.5"}')
            (same / "interface.json").write_text('{"version":"1.5.5"}')
            runtime = root / "runtime"
            runtime.mkdir()
            for folder in (new, same, runtime):
                overlay = folder / maintenance.SHOP_OVERLAY
                overlay.parent.mkdir(parents=True)
                overlay.write_text('{"HubCloseShopPopup": {}}')
                agent = folder / maintenance.SHOP_AGENT
                agent.parent.mkdir(parents=True)
                agent.write_text("# test")
            win32 = {"class_regex": "UnityWndClass", "window_regex": "gakumas", "mouse": "SendMessageWithCursorPos"}
            manifest = {"version": "1.5.5", "controller": [{"name": "PC", "type": "Win32", "win32": win32}]}
            (runtime / "interface.json").write_text(json.dumps(manifest))
            status = {"copyPath": str(runtime), "copyHealthy": True}
            targets = [
                maintenance.Target("gakumas", "regular", "普通", "hub", source=current, follow=True),
                maintenance.Target("gakumas", "variant", "UU", "hub", source=same, follow=True, with_uu=True),
            ]

            def process(command, **kwargs):
                result = Path(command[command.index("-ResultFile") + 1])
                result.write_text(json.dumps({"gakumas": {"source": str(new), "uu": str(same)}}))
                self.assertIn("-WithUu", command)
                self.assertEqual(command[command.index("-UpstreamVersion") + 1], "v1.5.5")
                self.assertEqual(command[command.index("-UpstreamHash") + 1], "a" * 64)
                return Mock(returncode=0)

            with (
                patch.object(maintenance, "ensure_profiles_idle") as idle,
                patch.object(maintenance.subprocess, "run", side_effect=process),
                patch.object(maintenance, "source_status", return_value=status),
                patch.object(maintenance, "sync_source") as sync,
            ):
                installed = maintenance.apply_hub(HUB, root, 36163, targets, {}, Mock(), ("v1.5.5", "a" * 64))
            self.assertEqual(installed, "1.5.5")
            idle.assert_called_once_with(36163, {"regular", "variant"})
            self.assertEqual(sync.call_args_list, [call(36163, "regular", new), call(36163, "variant", None)])
            win32["mouse"] = "PostMessageWithCursorPos"
            (runtime / "interface.json").write_text(json.dumps(manifest))
            with (
                patch.object(maintenance, "ensure_profiles_idle"),
                patch.object(maintenance.subprocess, "run", side_effect=process),
                patch.object(maintenance, "source_status", return_value=status),
                patch.object(maintenance, "sync_source"),
                self.assertRaisesRegex(ValueError, "鼠标补丁"),
            ):
                maintenance.apply_hub(HUB, root, 36163, targets, {}, Mock(), ("v1.5.5", "a" * 64))


if __name__ == "__main__":
    unittest.main()

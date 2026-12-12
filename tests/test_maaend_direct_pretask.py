import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch as mock_patch

from scripts import maaend_direct_pretask as pretask
from scripts import patch_maaend


class TestMaaEndDirectPretask(unittest.TestCase):
    def test_changes_only_launch_environment_and_forwards_options(self):
        original = {
            "LaunchGamePCRegion": "CN",
            "LaunchGamePCLauncherExe": {"LauncherExe": r"D:\终末地 游戏\Launcher.exe"},
            "LaunchGamePCGameSetting": "Yes",
            "FutureField": [1, {"quoted": 'example "quoted" text'}],
        }
        environment = {
            "HTTPS_PROXY": "https://local-proxy.invalid",
            "http_proxy": "http://local-proxy.invalid",
            "aLL_PrOXy": "socks5://local-proxy.invalid",
            "NO_PROXY": "localhost",
            "PATH": "keep",
        }
        with tempfile.TemporaryDirectory() as root:
            project = Path(root)
            for setting in (None, "Yes", "No"):
                with (
                    self.subTest(setting=setting),
                    mock_patch.dict(os.environ, environment, clear=True),
                    mock_patch.object(pretask.subprocess, "run") as run,
                ):
                    inherited = dict(os.environ)
                    run.return_value.returncode = 7
                    options = original if setting is None else {**original, pretask.DIRECT_OPTION: setting}
                    self.assertEqual(pretask.launch(project, json.dumps(options)), 7)
                    args = run.call_args.args[0]
                    executor = "go-service.exe" if os.name == "nt" else "go-service"
                    self.assertEqual(args[:3], [str(project / "agent" / executor), "--pretask", "LaunchGamePC"])
                    self.assertEqual(json.loads(args[3]), original)
                    self.assertEqual(run.call_args.kwargs["cwd"], project)
                    self.assertEqual(run.call_args.kwargs["env"], inherited if setting == "No" else {
                        "NO_PROXY": "localhost", "PATH": "keep",
                    })
                    self.assertEqual(dict(os.environ), inherited)

    def test_rejects_invalid_option_shape_before_running(self):
        with mock_patch.object(pretask.subprocess, "run") as run:
            for options in ("[]", json.dumps({pretask.DIRECT_OPTION: "Unexpected"})):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    pretask.launch(Path.cwd(), options)
            run.assert_not_called()


class TestPatchMaaEnd(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.interface = self.root / "interface.json"
        self.fragment = self.root / patch_maaend.FRAGMENT_PATH
        self.fragment.parent.mkdir(parents=True)
        self.wrapper = self.root / patch_maaend.WRAPPER_PATH
        self.wrapper.parent.mkdir()
        self.project = {
            "interface_version": 2,
            "name": "MaaEnd",
            "version": "v3.5.0",
            "github": "https://github.com/MaaEnd/MaaEnd",
            "mirrorchyan_rid": "MaaEnd",
            "mirrorchyan_multiplatform": True,
            "import": [patch_maaend.FRAGMENT_PATH, "tasks/pretasks/LaunchCloudWeb.json"],
            "controller": [{"name": "Win32-Front", "type": "Win32"}],
            "resource": [{"name": "官服"}],
            "agent": [{"child_exec": "agent/go-service"}],
        }
        self.task = {
            "name": "LaunchGamePC",
            "label": "$pretask.LaunchGamePC.label",
            "controller": ["Win32-Front"],
            "exec": "agent/go-service",
            "args": ["--pretask", "LaunchGamePC"],
            "option": ["LaunchGamePCRegion", "LaunchGamePCLauncherPath", "LaunchGamePCGameSetting"],
        }
        self.options = {key: {"type": "select"} for key in self.task["option"]}
        self.interface.write_text(json.dumps(self.project), encoding="utf-8")
        self.write_fragment()

    def write_fragment(self):
        self.fragment.write_text(json.dumps({"pretask": self.task, "option": self.options}), encoding="utf-8")

    def test_reuses_original_pretask_and_is_idempotent(self):
        self.assertTrue(patch_maaend.patch(self.interface))
        project = json.loads(self.interface.read_bytes())
        fragment = json.loads(self.fragment.read_bytes())
        self.assertEqual(project["name"], "DailyClearHubMaaEnd")
        self.assertEqual(project["label"], "终末地（启动直连）")
        for key in ("version", "import", "controller", "resource", "agent"):
            self.assertEqual(project[key], self.project[key])
        for key in ("github", "mirrorchyan_rid", "mirrorchyan_multiplatform"):
            self.assertNotIn(key, project)
        installed = fragment["pretask"]
        for key in ("name", "label", "controller"):
            self.assertEqual(installed[key], self.task[key])
        self.assertEqual(installed["exec"], "py")
        self.assertEqual(installed["args"][-1], "{PROJECT_DIR}/agent/maaend_direct_pretask.py")
        self.assertEqual(installed["option"], [*self.task["option"], pretask.DIRECT_OPTION])
        self.assertEqual(fragment["option"][pretask.DIRECT_OPTION]["default_case"], "Yes")
        for key in self.task["option"]:
            self.assertEqual(fragment["option"][key], self.options[key])
        self.assertEqual(self.wrapper.read_bytes(), Path(pretask.__file__).read_bytes())
        self.assertFalse(patch_maaend.patch(self.interface))

    def test_conflicting_upstream_task_is_left_unchanged(self):
        self.task["args"].append("upstream-launch-argument")
        self.write_fragment()
        before = self.interface.read_bytes(), self.fragment.read_bytes()
        with self.assertRaisesRegex(ValueError, "不同的启动配置"):
            patch_maaend.patch(self.interface)
        self.assertEqual((self.interface.read_bytes(), self.fragment.read_bytes()), before)
        self.assertFalse(self.wrapper.exists())

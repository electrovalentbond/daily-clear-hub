import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "integrations" / "dotabyss-automas"


def load_adapter_module(name):
    spec = importlib.util.spec_from_file_location(f"dotabyss_{name}", PROJECT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestDotAbyssAutoMas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(sys.modules, {
            "maa.agent.agent_server": SimpleNamespace(
                AgentServer=SimpleNamespace(custom_action=lambda _: lambda action: action)
            ),
            "maa.custom_action": SimpleNamespace(CustomAction=object),
        }):
            cls.agent = load_adapter_module("agent")
        cls.job = load_adapter_module("job")

    def test_auto_mas_starts_both_presets_with_popup_cleanup(self):
        interface = json.loads((PROJECT / "interface.json").read_text(encoding="utf-8"))
        pipeline = json.loads((PROJECT / "resource/pipeline/daily.json").read_text(encoding="utf-8"))
        tasks = {}
        for row in interface["task"]:
            action = pipeline[row["entry"]]["action"]["param"]
            self.assertEqual(action["custom_action"], "DailyClearDotAbyss")
            tasks[row["name"]] = action["custom_action_param"]["task"]
        self.assertEqual(set(tasks.values()), self.agent.TASKS)
        self.assertEqual(len(tasks), 9)
        self.assertEqual(set(self.agent.BATTLE_TASKS), set(self.job.BATTLE_MODULES))
        self.assertEqual(interface["task"][0]["name"], "DotAbyssPrepareHome")
        self.assertTrue(interface["task"][0]["default_check"])
        self.assertEqual(
            [tasks[row["name"]] for row in interface["preset"][0]["task"] if row["enabled"]],
            ["prepare_home", "claim_gifts_new", "claim_missions"],
        )
        self.assertEqual(
            [tasks[row["name"]] for row in interface["preset"][1]["task"] if row["enabled"]],
            ["prepare_home", "expedition", "adventure_forces", "adventure_intercept", "mirror_corridor"],
        )
        self.assertNotIn("github", interface)

    def test_startup_failure_stops_this_queue_without_waiting(self):
        for status in ("done", "wrong_scene", subprocess.TimeoutExpired("job.py", 150)):
            with self.subTest(status=status), redirect_stdout(StringIO()), patch.object(
                self.agent, "execute_task", side_effect=[status],
            ):
                tasker = SimpleNamespace(stopping=False, post_stop=Mock())
                args = SimpleNamespace(custom_action_param='{"task":"prepare_home"}')
                result = self.agent.DailyClearDotAbyss().run(SimpleNamespace(tasker=tasker), args)
                if status == "done":
                    self.assertTrue(result)
                    tasker.post_stop.assert_not_called()
                else:
                    self.assertFalse(result)
                    tasker.post_stop.assert_called_once_with()
                    tasker.post_stop.return_value.wait.assert_not_called()

    def test_faction_and_interception_defeat_logs_an_error_without_retrying_the_queue(self):
        for task in self.agent.BATTLE_TASKS:
            with self.subTest(task=task), patch.object(
                self.agent, "execute_task", return_value="defeat",
            ) as execute, redirect_stdout(StringIO()) as output:
                args = SimpleNamespace(custom_action_param=json.dumps({"task": task}))
                handled = self.agent.DailyClearDotAbyss().run(None, args)
                execute.assert_called_once_with(None, task)
                self.assertEqual(handled, task in {"adventure_forces", "adventure_intercept"})
                self.assertIn("战斗失败", output.getvalue())

    def test_agent_requires_the_selected_task_and_valid_process_result(self):
        context = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=SimpleNamespace(info={
            "type": "win32", "hwnd": 222,
        })))
        project = Path("/dotabyss")

        def make_command_run(task, status, code):
            def execute(command, cwd, timeout, stdout, stderr, cancelled):
                self.assertEqual(command[-3:-1], ["claim_missions", "222"])
                self.assertEqual(cwd, project)
                self.assertEqual(stdout, subprocess.DEVNULL)
                self.assertEqual(stderr, subprocess.DEVNULL)
                self.assertFalse(cancelled())
                Path(command[-1]).write_text(json.dumps({"task": task, "status": status}), encoding="utf-8")
                return code

            return execute

        with patch.object(self.agent, "installed_paths", return_value=(ROOT, project)):
            for task, status, code, expected in (
                ("claim_missions", "done", 0, "done"),
                ("claim_missions", "blocked", 0, "blocked"),
                ("other", "done", 0, ValueError),
                ("claim_missions", "done", 1, ValueError),
            ):
                with self.subTest(task=task, status=status, code=code), patch(
                    "core.scheduler.run_command", side_effect=make_command_run(task, status, code),
                ):
                    if expected is ValueError:
                        with self.assertRaises(ValueError):
                            self.agent.execute_task(context, "claim_missions")
                    else:
                        self.assertEqual(self.agent.execute_task(context, "claim_missions"), expected)

    def test_job_uses_only_the_bound_dmm_window_and_does_not_copy_model_output(self):
        class DeviceError(RuntimeError):
            pass

        class BattleError(RuntimeError):
            pass

        class Brain:
            pass

        class GameDevice:
            def __init__(self):
                window = self._find_window("ドットアビスX")
                if window is None:
                    raise DeviceError("invalid window")
                self.hwnd = window.hwnd
                self.ctrl = SimpleNamespace(set_screenshot_use_raw_size=lambda enabled: enabled)

            def bring_to_front(self):
                pass

            def screenshot(self):
                return SimpleNamespace(shape=(720, 1280, 3))

        windows = [
            SimpleNamespace(hwnd=111, class_name="UnityWndClass", window_name="ドットアビスX"),
            SimpleNamespace(hwnd=222, class_name="UnityWndClass", window_name="ドットアビスX"),
            SimpleNamespace(hwnd=333, class_name="Chrome_WidgetWin_1", window_name="ドットアビスX"),
            SimpleNamespace(hwnd=444, class_name="UnityWndClass", window_name="ドットアビス"),
        ]
        startup = Mock()
        home = Mock()
        calls = Mock()
        calls.attach_mock(startup, "startup")
        run_selected = Mock(return_value=[{"task": "claim_gifts_new", "status": "done", "detail": "secret"}])
        calls.attach_mock(run_selected, "run_selected")
        fake_modules = {
            "battles.common": SimpleNamespace(
                BattleError=BattleError,
                BattleUI=lambda device: SimpleNamespace(device=device, resume_startup=startup, home=home),
            ),
            "dotabyss_agent.brain": SimpleNamespace(Brain=Brain),
            "dotabyss_agent.device": SimpleNamespace(
                GameDevice=GameDevice, DeviceError=DeviceError,
                Toolkit=SimpleNamespace(find_desktop_windows=lambda: windows),
            ),
            "dotabyss_agent.runner": SimpleNamespace(run_selected=run_selected),
            "openai": SimpleNamespace(OpenAIError=RuntimeError),
        }
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, fake_modules), patch.object(
            sys, "path", sys.path.copy(),
        ):
            result = Path(directory) / "result.json"
            with patch.object(sys, "argv", ["job.py", "claim_gifts_new", "222", str(result)]):
                self.job.main()
            self.assertEqual(json.loads(result.read_text(encoding="utf-8")), {
                "task": "claim_gifts_new", "status": "done",
            })
            self.assertEqual(self.job.task_status("claim_gifts_new", 333), "window")
            with patch.dict(sys.modules, {"dotabyss_agent.brain": None, "openai": None}):
                self.assertEqual(self.job.task_status("prepare_home", 444), "done")
            with patch.object(self.job, "run_battle_task", return_value="skipped") as local:
                self.assertEqual(self.job.task_status("mirror_corridor", 444), "skipped")
                self.assertEqual(local.call_args.args[1].device.hwnd, 444)
        run_selected.assert_called_once()
        home.assert_called_once_with()
        startup.assert_called_once_with(SimpleNamespace(shape=(720, 1280, 3)))
        self.assertEqual([item[0] for item in calls.mock_calls], ["startup", "run_selected"])
        self.assertEqual(run_selected.call_args.args, (["claim_gifts_new"],))
        self.assertEqual(run_selected.call_args.kwargs["_device"].hwnd, 222)
        self.assertIsInstance(run_selected.call_args.kwargs["_brain"], Brain)
        self.assertFalse(run_selected.call_args.kwargs["update_knowledge"])

    def test_startup_dismisses_each_login_reward_before_the_calendar_skip(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def frame(*anchors):
            image = np.zeros((720, 1280, 3), dtype=np.uint8)
            for name, x, y in anchors:
                template = common.template(name)
                height, width = template.shape[:2]
                image[y:y + height, x:x + width] = template
            return image

        skip = ("common_login_bonus_skip", 1157, 8)
        receipt = frame(("common_login_reward_title", 526, 181),
                        ("common_claim_next", 565, 504), skip)
        home = ("common_home_active", 101, 640)
        screens = [
            frame(("common_sound_notice", 447, 416), ("common_sound_ok", 650, 455)),
            receipt,
            receipt,
            frame(skip),
            frame(home, ("common_exit_title", 562, 198), ("common_exit_cancel", 443, 455)),
            frame(home),
        ]
        device = Mock()
        device.screenshot.side_effect = lambda: screens[0]
        device.click.side_effect = lambda *_: screens.pop(0)
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance):
            common.BattleUI(device).resume_startup(screens[0])

        self.assertEqual(device.click.call_args_list, [
            call(744, 480), call(642, 520), call(642, 520), call(1215, 31), call(537, 481),
        ])

    def test_navigation_retries_an_ignored_click_and_waits_through_loading(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        elapsed = 0.0
        click_times = []
        device = Mock()
        ui = common.BattleUI(device)

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def screenshot():
            if len(click_times) < 2:
                return "parent"
            if elapsed < click_times[-1] + 3:
                return "loading"
            return "detail"

        device.screenshot.side_effect = screenshot
        device.click.side_effect = lambda *_: click_times.append(elapsed)
        with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance), patch.object(
            ui, "close_overlays", return_value=False,
        ):
            result = ui.navigate(
                lambda frame: (40, 20, 20, 20) if frame == "parent" else None,
                lambda frame: frame == "detail",
                description="关卡详情",
            )

        self.assertEqual(result, "detail")
        self.assertEqual(device.click.call_args_list, [call(50, 30), call(50, 30)])
        self.assertGreaterEqual(click_times[1] - click_times[0], 2)

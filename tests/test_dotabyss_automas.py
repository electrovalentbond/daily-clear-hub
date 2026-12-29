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

    def test_standalone_runtime_needs_only_hub_and_its_own_venv(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            python = folder / ".venv" / "Scripts" / "python.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            config = folder / "local.json"
            config.write_text(json.dumps({"hub_root": str(ROOT), "runtime_root": str(folder)}))
            with patch.object(self.agent, "INSTALL_CONFIG", config):
                self.assertEqual(self.agent.installed_paths(), (ROOT, folder))
                python.unlink()
                with self.assertRaises(ValueError):
                    self.agent.installed_paths()

    def test_auto_mas_starts_both_presets_with_popup_cleanup(self):
        interface = json.loads((PROJECT / "interface.json").read_text(encoding="utf-8"))
        pipeline = json.loads((PROJECT / "resource/pipeline/daily.json").read_text(encoding="utf-8"))
        tasks = {}
        for row in interface["task"]:
            action = pipeline[row["entry"]]["action"]
            self.assertEqual(action["type"], "Custom")
            self.assertEqual(action["param"]["custom_action"], "DailyClearDotAbyss")
            tasks[row["name"]] = action["param"]["custom_action_param"]["task"]
        self.assertEqual(set(tasks.values()), self.agent.TASKS)
        self.assertEqual(len(tasks), 12)
        self.assertEqual(self.agent.TASKS, {self.agent.STARTUP_TASK, self.agent.SHUTDOWN_TASK, *self.job.TASK_HANDLERS})
        self.assertEqual(interface["task"][0]["name"], "DotAbyssPrepareHome")
        self.assertTrue(interface["task"][0]["default_check"])
        self.assertEqual(
            [tasks[row["name"]] for row in interface["preset"][0]["task"] if row["enabled"]],
            ["prepare_home", "claim_gifts_new", "character_gifts", "claim_missions"],
        )
        self.assertEqual(
            [tasks[row["name"]] for row in interface["preset"][1]["task"] if row["enabled"]],
            ["prepare_home", "expedition", "adventure_forces", "adventure_intercept", "mirror_corridor"],
        )
        self.assertNotIn("github", interface)

    def test_shutdown_is_maintenance_guarded_and_requires_opt_in(self):
        interface = json.loads((PROJECT / "interface.json").read_text(encoding="utf-8"))
        pipeline = json.loads((PROJECT / "resource/pipeline/daily.json").read_text(encoding="utf-8"))
        name = "DotAbyssShutdown"
        self.assertEqual(len(interface["task"]), 12)
        shutdown = interface["task"][-1]
        self.assertEqual(shutdown["name"], name)
        self.assertEqual(shutdown["entry"], name)
        self.assertIs(shutdown["default_check"], False)
        for preset in interface["preset"]:
            with self.subTest(preset=preset["name"]):
                self.assertNotIn(name, [row["name"] for row in preset["task"]])
        self.assertEqual(pipeline[name], {
            "recognition": "DirectHit",
            "action": {
                "type": "Custom",
                "param": {"custom_action": "DailyClearDotAbyss", "custom_action_param": {"task": "shutdown"}},
            },
        })

    def test_maintenance_marks_every_remaining_task_successful_without_game_input(self):
        for first, preceding in (("prepare_home", ()), ("expedition", ("prepare_home",))):
            with self.subTest(first=first):
                pending = sorted(self.agent.TASKS.difference((*preceding, first, "shutdown")))
                queue = (*preceding, first, *pending, "shutdown")
                tasker = Mock(stopping=False)
                context = SimpleNamespace(tasker=tasker)
                with (
                    patch.object(self.agent, "_maintenance_skip_active", False),
                    patch.object(self.agent, "execute_task", side_effect=["done"] * len(preceding) + ["maintenance"]) as execute,
                    redirect_stdout(StringIO()) as log,
                ):
                    for task in queue:
                        args = SimpleNamespace(custom_action_param=json.dumps({"task": task}))
                        self.assertTrue(self.agent.DailyClearDotAbyss().run(context, args))
                self.assertEqual(execute.call_args_list, [call(context, task) for task in (*preceding, first)])
                self.assertEqual(tasker.mock_calls, [])
                self.assertIn("关闭游戏，因游戏更新维护跳过，按成功结束", log.getvalue())

    def test_ordinary_shutdown_still_calls_the_bound_win32_controller(self):
        tasker = Mock(stopping=False)
        tasker.controller.connected = True

        def stop_app(_package):
            tasker.controller.connected = False

        tasker.controller.post_stop_app.side_effect = stop_app
        context = SimpleNamespace(tasker=tasker)
        args = SimpleNamespace(custom_action_param='{"task":"shutdown"}')
        with patch.object(self.agent, "execute_task", return_value="done") as execute, redirect_stdout(StringIO()):
            self.assertTrue(self.agent.DailyClearDotAbyss().run(context, args))

        execute.assert_called_once_with(context, "shutdown")
        self.assertEqual(tasker.mock_calls, [call.controller.post_stop_app("")])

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

    def test_403_in_any_task_waits_then_closes_the_bound_app_and_stops_the_attempt(self):
        for task in self.agent.TASKS:
            with self.subTest(task=task):
                elapsed = 0.0
                tasker = Mock(stopping=False)
                tasker.controller.connected = True
                closure = tasker.controller.post_stop_app.return_value
                closure.job_id = 1
                closure.failed = False

                def advance(seconds):
                    nonlocal elapsed
                    self.assertLessEqual(seconds, 1)
                    tasker.post_stop.assert_not_called()
                    if elapsed < 60:
                        tasker.controller.post_stop_app.assert_not_called()
                    else:
                        tasker.controller.post_stop_app.assert_called_once_with("")
                        tasker.controller.connected = False
                    elapsed += seconds

                with (
                    patch.object(self.agent, "monotonic", lambda: elapsed),
                    patch.object(self.agent, "sleep", advance),
                    patch.object(self.agent, "execute_task", return_value="session_expired") as execute,
                    redirect_stdout(StringIO()) as output,
                ):
                    context = SimpleNamespace(tasker=tasker)
                    args = SimpleNamespace(custom_action_param=json.dumps({"task": task}))
                    self.assertFalse(self.agent.DailyClearDotAbyss().run(context, args))

                execute.assert_called_once_with(context, task)
                self.assertEqual(elapsed, 60.25)
                self.assertEqual(tasker.mock_calls, [call.controller.post_stop_app(""), call.post_stop()])
                self.assertIn("AUTO-MAS 重试", output.getvalue())

    def test_stopping_during_403_wait_leaves_the_game_open(self):
        tasker = Mock(stopping=False)

        def stop(_seconds):
            tasker.stopping = True

        with patch.object(self.agent, "sleep", side_effect=stop), redirect_stdout(StringIO()):
            self.assertFalse(self.agent.recover_session(SimpleNamespace(tasker=tasker)))

        tasker.controller.post_stop_app.assert_not_called()
        tasker.post_stop.assert_not_called()

    def test_failed_403_shutdown_still_stops_processing_the_old_window(self):
        tasker = Mock(stopping=False)
        tasker.controller.connected = True
        closure = tasker.controller.post_stop_app.return_value
        closure.job_id = 1
        closure.failed = True
        with patch.object(self.agent, "monotonic", side_effect=[0, 60, 60]), redirect_stdout(StringIO()) as output:
            self.assertFalse(self.agent.recover_session(SimpleNamespace(tasker=tasker)))

        tasker.post_stop.assert_called_once_with()
        self.assertIn("无法关闭出现 403 的游戏窗口", output.getvalue())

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
                ("claim_missions", "session_expired", 0, "session_expired"),
                ("claim_missions", "maintenance", 0, "maintenance"),
                ("claim_missions", "maintenance", 1, ValueError),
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

    def test_all_tasks_run_on_the_selected_window_without_the_model_runner(self):
        class DeviceError(RuntimeError):
            pass

        class BattleError(RuntimeError):
            pass

        class SessionExpired(BattleError):
            status = "session_expired"
            frame = object()

        class ServerMaintenance(BattleError):
            status = "maintenance"

        resize_frames = iter(((720, 1275, 3), (720, 1280, 3)))

        class GameDevice:
            def __init__(self, hwnd):
                self.hwnd = hwnd

            def screenshot(self):
                if self.hwnd == 555:
                    raise SessionExpired("403")
                if self.hwnd == 777:
                    raise ServerMaintenance("游戏更新维护中")
                shape = next(resize_frames) if self.hwnd == 666 else (720, 1280, 3)
                return SimpleNamespace(shape=shape)

        windows = [
            SimpleNamespace(hwnd=111, class_name="UnityWndClass", window_name="ドットアビスX"),
            SimpleNamespace(hwnd=222, class_name="UnityWndClass", window_name="ドットアビスX"),
            SimpleNamespace(hwnd=333, class_name="Chrome_WidgetWin_1", window_name="ドットアビスX"),
            SimpleNamespace(hwnd=444, class_name="UnityWndClass", window_name="ドットアビス"),
            SimpleNamespace(hwnd=555, class_name="UnityWndClass", window_name="ドットアビス"),
            SimpleNamespace(hwnd=666, class_name="UnityWndClass", window_name="ドットアビス"),
            SimpleNamespace(hwnd=777, class_name="UnityWndClass", window_name="ドットアビス"),
        ]
        home = Mock()
        resize = Mock(side_effect=lambda hwnd, *_: (1275, 720) if hwnd == 666 else (1280, 720))
        fake_modules = {
            "battles.common": SimpleNamespace(
                SCENE_WIDTH=1280,
                SCENE_HEIGHT=720,
                BattleError=BattleError,
                ServerMaintenance=ServerMaintenance,
                SessionExpired=SessionExpired,
                BattleUI=lambda device, *, battle_task: SimpleNamespace(
                    device=device, home=home, capture=lambda **_: device.screenshot(), battle_task=battle_task,
                ),
            ),
            "battles.win32_window": SimpleNamespace(WindowResizeError=RuntimeError, resize_client_area=resize),
            "battles.device": SimpleNamespace(
                GameDevice=GameDevice, DeviceError=DeviceError,
                Toolkit=SimpleNamespace(find_desktop_windows=lambda: windows),
            ),
            "openai": None,
        }
        handlers = {}
        for task, (module, function) in self.job.TASK_HANDLERS.items():
            handler = Mock(return_value="done")
            setattr(fake_modules.setdefault(f"battles.{module}", SimpleNamespace()), function, handler)
            handlers[task] = handler
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, fake_modules), patch.object(
            sys, "path", sys.path.copy(),
        ):
            result = Path(directory) / "result.json"
            with patch.object(sys, "argv", ["job.py", "claim_gifts_new", "222", str(result)]):
                self.job.main()
            self.assertEqual(json.loads(result.read_text(encoding="utf-8")), {
                "task": "claim_gifts_new", "status": "done",
            })
            handlers["claim_gifts_new"].assert_called_once()
            self.assertEqual(handlers["claim_gifts_new"].call_args.args[0].device.hwnd, 222)
            self.assertFalse(handlers["claim_gifts_new"].call_args.args[0].battle_task)
            resize.assert_called_once_with(222, 1280, 720)
            self.assertEqual(self.job.task_status("claim_gifts_new", 333), "window")
            resize.assert_called_once_with(222, 1280, 720)
            handlers["claim_gifts_new"].call_args.args[0].restore_window()
            self.assertEqual(resize.call_args_list, [call(222, 1280, 720)] * 2)
            self.assertEqual(self.job.task_status("prepare_home", 444), "done")
            resize_report = Mock()
            with patch.object(self.job, "sleep"):
                self.assertEqual(self.job.task_status("prepare_home", 666, resize_report), "done")
            resize.assert_called_with(666, 1280, 720)
            resize_report.assert_called_once_with("已将游戏客户区从 1275×720 调整至 1280×720")
            report = Mock()
            with patch.object(self.job, "save_failure_frame") as save:
                self.assertEqual(
                    self.job.task_status("claim_gifts_new", 555, report, record_failure=True), "session_expired",
                )
                self.assertEqual(save.call_args.args[0], "claim_gifts_new-403")
                self.assertIs(save.call_args.kwargs["frame"], SessionExpired.frame)
            report.assert_called_once_with("403")
            report.reset_mock()
            with patch.object(self.job, "save_failure_frame") as save:
                self.assertEqual(self.job.task_status("prepare_home", 777, report, record_failure=True), "maintenance")
                self.assertEqual(self.job.task_status("shutdown", 777, report, record_failure=True), "maintenance")
                save.assert_not_called()
            self.assertEqual(report.call_args_list, [call("游戏更新维护中")] * 2)
            self.assertEqual(self.job.task_status("shutdown", 444), "done")
            handlers["claim_gifts_new"].assert_called_once()
            for task, handler in handlers.items():
                if task != "claim_gifts_new":
                    with self.subTest(task=task):
                        self.assertEqual(self.job.task_status(task, 444), "done")
                        handler.assert_called_once()
                        self.assertEqual(handler.call_args.args[0].device.hwnd, 444)
                        self.assertEqual(handler.call_args.args[0].battle_task, task in self.agent.BATTLE_TASKS)
        self.assertEqual(home.call_count, len(handlers) + 2)

    def test_post_resize_capture_waits_for_new_frame_and_preserves_failure_status(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles.common import BattleError, SessionExpired
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        expected = (1280, 720)
        old_frame = SimpleNamespace(shape=(720, 1275, 3))
        new_frame = SimpleNamespace(shape=(720, 1280, 3))
        arbitrary_size = BattleError("实际客户区截图为 1600×900", status="resolution")
        for sequence in ([old_frame, new_frame], [arbitrary_size, new_frame]):
            ui = SimpleNamespace(capture=Mock(side_effect=sequence))
            with patch.object(self.job, "sleep"):
                self.assertEqual(self.job._capture_after_resize(ui, expected), expected)
            self.assertEqual(ui.capture.call_args_list, [call(raw=True)] * 2)

        ui = SimpleNamespace(capture=Mock(return_value=old_frame))
        with patch.object(self.job, "monotonic", side_effect=[0, 2]):
            self.assertEqual(self.job._capture_after_resize(ui, expected), (1275, 720))

        ui = SimpleNamespace(capture=Mock(side_effect=arbitrary_size))
        with patch.object(self.job, "monotonic", side_effect=[0, 2]), self.assertRaises(BattleError) as exc:
            self.job._capture_after_resize(ui, expected)
        self.assertIs(exc.exception, arbitrary_size)

        expired = SessionExpired(old_frame)
        ui = SimpleNamespace(capture=Mock(side_effect=expired))
        with self.assertRaises(SessionExpired) as exc:
            self.job._capture_after_resize(ui, expected)
        self.assertIs(exc.exception.frame, old_frame)
        ui.capture.assert_called_once_with(raw=True)

    def test_monthly_renewal_requires_both_headers_and_a_bright_close(self):
        try:
            import numpy as np
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        ui = common.BattleUI(Mock())
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        icon = common.template("faction_sweep_close")
        frame[28:63, 995:1029] = icon
        self.assertIsNone(ui._overlay_button(frame))
        frame[28:64, 270:985] = (110, 50, 60)
        frame[35:53, 484:793:2] = 255
        self.assertIsNone(ui._overlay_button(frame))
        frame[252:288, 270:985] = (111, 46, 91)
        frame[260:277, 528:750:2] = 240
        self.assertEqual(ui._recovery_button(frame), (995, 28, 34, 35))
        self.assertEqual(ui._overlay_button(frame), (995, 28, 34, 35))
        frame[28:63, 995:1029] = icon // 2
        self.assertIs(ui._overlay_button(frame), common.WAIT_FOR_POPUP)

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
            frame(("common_confirm", 608, 94), ("common_exit_cancel", 443, 562),
                  ("faction_sweep_close", 998, 92)),
            frame(("common_confirm", 608, 161), ("faction_sweep_close", 995, 159)),
            frame(home, ("common_exit_title", 562, 198), ("common_exit_cancel", 443, 455)),
            frame(home, ("common_back", 14, 12)),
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
            common.BattleUI(device).home()

        self.assertEqual(device.click.call_args_list, [
            call(744, 480), call(642, 520), call(642, 520), call(1215, 31),
            call(537, 588), call(1012, 176), call(537, 481), call(48, 36),
        ])

    def test_startup_clears_the_native_1275_pixel_sound_prompt(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        crop = cv2.imread(str(ROOT / "tests/images/dotabyss_sound_notice_1275.png"))
        self.assertIsNotNone(crop)
        sound = np.zeros((720, 1275, 3), dtype=np.uint8)
        sound[409:510, 438:840] = crop
        home = np.zeros((720, 1280, 3), dtype=np.uint8)
        anchor = common.template("common_home_active")
        height, width = anchor.shape[:2]
        home[640:640 + height, 101:101 + width] = anchor
        home = cv2.resize(home, (1275, 720))

        device = Mock()
        device.screenshot.side_effect = lambda: home if device.click.call_count else sound
        elapsed = 0.

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        ui = common.BattleUI(device)
        with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance):
            self.assertIs(ui.capture(raw=True), sound)
            ui.home()

        device.click.assert_called_once_with(740, 478)

    def test_viewport_rejects_unsupported_sizes_and_maps_native_swipe_endpoints(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        device = Mock()
        ui = common.BattleUI(device)
        device.screenshot.return_value = np.zeros((720, 1275, 3), dtype=np.uint8)
        self.assertEqual(ui.capture().shape, (720, 1280, 3))
        ui.swipe(450, 300, 910, 300, 1050)
        device.swipe.assert_called_once_with(448, 300, 906, 300, 1050)

        for width, height in ((1274, 720), (1286, 720), (1280, 719), (1920, 1080)):
            with self.subTest(width=width, height=height):
                device.screenshot.return_value = np.zeros((height, width, 3), dtype=np.uint8)
                with self.assertRaises(common.BattleError) as error:
                    ui.capture()
                self.assertEqual(error.exception.status, "resolution")
                self.assertIn(f"{width}×{height}", str(error.exception))

    def test_startup_closes_the_browser_notice_with_the_left_control(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def place(frame, name, x, y):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        home = np.zeros((720, 1280, 3), dtype=np.uint8)
        place(home, "common_home_active", 101, 640)
        notice = home // 2
        place(notice, "common_web_copy", 370, 313)
        place(notice, "claims_close", 498, 463)
        place(notice, "common_sound_ok", 650, 455)

        device = Mock()
        device.screenshot.side_effect = lambda: home if device.click.call_count >= 2 else notice
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance):
            common.BattleUI(device).home()

        self.assertEqual(device.click.call_args_list, [call(536, 477), call(536, 477)])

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
            if len(click_times) < 5:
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
                description="关卡详情", timeout=20, offsets=((0, 0), (2, -1)),
            )

        self.assertEqual(result, "detail")
        self.assertEqual(device.click.call_args_list, [call(50, 30), call(52, 29)] * 2 + [call(50, 30)])
        self.assertTrue(all(later - earlier >= 2 for earlier, later in zip(click_times, click_times[1:])))

    def test_submit_only_retries_a_continuously_visible_confirmation(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        for accepted_first, expected_clicks in ((False, 2), (True, 1)):
            with self.subTest(accepted_first=accepted_first):
                elapsed = 0.0
                click_times = []
                device = Mock()
                ui = common.BattleUI(device)

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def screenshot():
                    if accepted_first and click_times:
                        since = elapsed - click_times[0]
                        if since < 1.5:
                            return "loading"
                        return "receipt" if since > 7 else "confirm"
                    return "receipt" if len(click_times) == 2 else "confirm"

                device.screenshot.side_effect = screenshot
                device.click.side_effect = lambda *_: click_times.append(elapsed)
                with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance), patch.object(
                    ui, "close_overlays", return_value=False,
                ):
                    result = ui.navigate(
                        lambda frame: (40, 20, 20, 20) if frame == "confirm" else None,
                        lambda frame: frame == "receipt",
                        description="领取回执", submit=True,
                    )

                self.assertEqual(result, "receipt")
                self.assertTrue(ui.submitted)
                self.assertEqual(device.click.call_args_list, [call(50, 30)] * expected_clicks)
                if expected_clicks == 2:
                    self.assertGreaterEqual(click_times[1] - click_times[0], common.SUBMIT_RETRY_SECONDS)

    def test_battle_retries_auto_and_reward_dismissal_without_repeating_speed(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        elapsed = 0.0
        scene = "battle"
        auto = (900, 652, 20, 20)
        speed = (1040, 652, 20, 20)
        taps = {(910, 662): 0, (1050, 662): 0, (2, 2): 0}

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def find(name, frame, **_):
            if frame == "battle":
                return {
                    "common_pause": (1190, 660, 20, 20),
                    "common_auto_off": auto if taps[(910, 662)] < 2 else None,
                    "common_speed_off": speed if not taps[(1050, 662)] else None,
                }.get(name)
            if frame == "reward" and name == "common_claim_next":
                return (550, 650, 20, 20)
            return None

        def click(x, y):
            nonlocal scene
            taps[(x, y)] += 1
            if scene == "battle" and taps[(910, 662)] == 2 and taps[(1050, 662)]:
                scene = "reward"
            if scene == "reward" and taps[(2, 2)] == 2:
                scene = "home"

        device = SimpleNamespace(screenshot=lambda: scene, click=click)
        ui = common.BattleUI(device)
        with (
            patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance),
            patch.object(ui, "find", side_effect=find), patch.object(ui, "find_bright", side_effect=find),
            patch.object(ui, "close_overlays", return_value=False),
            patch.object(ui, "_navigation_visible", side_effect=lambda frame: frame == "home"),
        ):
            ui.battle()

        self.assertEqual(taps, {(910, 662): 2, (1050, 662): 1, (2, 2): 2})

    def test_home_recovers_through_a_skip_confirmation_and_quest_details(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def place(frame, name, x, y, *, dim=1):
            template = common.template(name)
            height, width = template.shape[:2]
            frame[y:y + height, x:x + width] = template // dim

        details = np.zeros((720, 1280, 3), dtype=np.uint8)
        place(details, "exploration_detail", 560, 33)
        place(details, "exploration_detail_close", 1193, 28)
        place(details, "common_back", 14, 12, dim=4)
        confirmation = details // 2
        place(confirmation, "interception_skip_message", 513, 256)
        place(confirmation, "interception_skip_cancel", 477, 468)
        quest = np.zeros_like(details)
        place(quest, "common_home_tab", 101, 644)
        home = np.zeros_like(details)
        place(home, "common_home_active", 101, 640)

        screens = [confirmation, details, quest, home]
        device = Mock()
        device.screenshot.side_effect = lambda: screens[0]

        def after_click(*_):
            if device.click.call_count > 1:  # The game ignored the first Cancel tap.
                screens.pop(0)

        device.click.side_effect = after_click
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance):
            common.BattleUI(device).home()

        self.assertEqual(device.click.call_args_list, [
            call(537, 485), call(537, 485), call(1211, 46), call(128, 663),
        ])

    def test_recovery_replays_only_navigation_before_a_submission(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles.common import BattleError
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        for submitted, status, effects, result, calls, home_calls in (
            (False, "wrong_scene", [None, "done"], "done", 2, 2),
            (True, "wrong_scene", [None], "wrong_scene", 1, 0),
            (False, "defeat", [None], "defeat", 1, 1),
            (True, "failed", [None], "failed", 1, 0),
        ):
            with self.subTest(submitted=submitted, status=status):
                effects[0] = BattleError("场景回放", status=status)
                run = Mock(side_effect=effects)
                ui = SimpleNamespace(submitted=submitted, home=Mock())
                with patch.object(self.job, "import_module", return_value=SimpleNamespace(run=run)):
                    self.assertEqual(self.job.run_local_task("adventure_intercept", ui, Mock()), result)
                self.assertEqual(run.call_count, calls)
                self.assertEqual(ui.home.call_count, home_calls)

        ui = SimpleNamespace(submitted=True, home=Mock(side_effect=BattleError("主页未打开")))
        task = SimpleNamespace(run=Mock(return_value="skipped"))
        report = Mock()
        with patch.object(self.job, "import_module", return_value=task):
            self.assertEqual(self.job.run_local_task("daily_pack", ui, report), "skipped")
        task.run.assert_called_once_with(ui)
        report.assert_called_once_with("返回主城失败（主页未打开）")

    def test_final_failure_stays_visible_until_automas_captures_it(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles.common import BattleError
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        run = Mock(side_effect=BattleError("探索入口仍未识别", status="wrong_scene"))
        ui = SimpleNamespace(submitted=False, home=Mock())
        report = Mock()
        with (
            patch.object(self.job, "import_module", return_value=SimpleNamespace(run=run)),
            patch.object(self.job, "save_failure_frame") as save,
        ):
            self.assertEqual(self.job.run_local_task("expedition", ui, report, record_failure=True), "wrong_scene")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(save.call_args_list, [call("expedition", ui, report)] * 2)
        ui.home.assert_called_once_with()

    def test_capture_parks_the_cursor_before_reading_a_hovered_screen(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        device = Mock()
        device.park_cursor.side_effect = [True, False]
        device.screenshot.return_value = "unobstructed"
        with patch.object(common, "sleep") as sleep:
            ui = common.BattleUI(device)
            self.assertEqual(ui.capture(), "unobstructed")
            self.assertEqual(ui.capture(), "unobstructed")
        self.assertEqual(device.method_calls, [call.park_cursor(), call.screenshot()] * 2)
        sleep.assert_called_once_with(0.2)

    def test_403_stops_navigation_before_matching_or_clicking_the_underlying_scene(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for name, x, y in (("common_session_title", 521, 31), ("common_session_body", 414, 336)):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        device = Mock()
        ui = common.BattleUI(device)
        source = Mock()
        destination = Mock()
        for sample in (frame, cv2.resize(frame, (1275, 720))):
            with self.subTest(width=sample.shape[1]):
                device.screenshot.return_value = sample
                with self.assertRaises(common.SessionExpired) as error:
                    ui.navigate(source, destination, description="领奖", submit=True)
                self.assertIs(error.exception.frame, sample)
        source.assert_not_called()
        destination.assert_not_called()
        device.click.assert_not_called()
        self.assertFalse(ui.submitted)

        another_code = frame.copy()
        another_code[338:361, 848:867] = another_code[338:361, 827:846]
        device.screenshot.return_value = another_code
        self.assertIs(ui.capture(), another_code)
        device.screenshot.return_value = frame // 3
        self.assertIs(ui.capture(), device.screenshot.return_value)

    def test_maintenance_screen_requires_its_title_and_foreground_body(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        title, body = np.zeros((720, 1280, 3), dtype=np.uint8), np.zeros((720, 1280, 3), dtype=np.uint8)
        for target, name, x, y in ((title, "client_maintenance_title", 378, 218),
                                   (body, "client_maintenance_body", 429, 406)):
            asset = common.template(name)
            height, width = asset.shape[:2]
            target[y:y + height, x:x + width] = asset
        notice = title + body  # The changing maintenance end time is absent.
        device = Mock()
        ui = common.BattleUI(device)
        for frame in (notice, cv2.resize(notice, (1275, 720))):
            device.screenshot.return_value = frame
            with self.assertRaises(common.ServerMaintenance) as error:
                ui.home()
            self.assertEqual(error.exception.status, "maintenance")
        for frame in (title, body, notice // 3):
            device.screenshot.return_value = frame
            self.assertIs(ui.capture(), frame)
        device.click.assert_not_called()

    def test_maintenance_during_a_task_or_its_return_to_home_ends_the_queue_attempt(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles.common import ServerMaintenance
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        for during_home in (False, True):
            with self.subTest(during_home=during_home):
                error = ServerMaintenance()
                run = Mock(return_value="done", side_effect=None if during_home else error)
                ui = SimpleNamespace(home=Mock(side_effect=error if during_home else None))
                with (
                    patch.object(self.job, "import_module", return_value=SimpleNamespace(run=run)),
                    patch.object(self.job, "save_failure_frame") as save,
                    self.assertRaises(ServerMaintenance),
                ):
                    self.job.run_local_task("expedition", ui, Mock(), record_failure=True)
                run.assert_called_once_with(ui)
                self.assertEqual(ui.home.call_count, int(during_home))
                save.assert_not_called()

    def test_403_during_a_task_or_its_return_to_home_is_propagated_without_a_replay(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles.common import SessionExpired
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        for during_home in (False, True):
            with self.subTest(during_home=during_home):
                error = SessionExpired(object())
                run = Mock(return_value="done", side_effect=None if during_home else error)
                home = Mock(side_effect=error if during_home else None)
                ui = SimpleNamespace(submitted=True, home=home)
                with (
                    patch.object(self.job, "import_module", return_value=SimpleNamespace(run=run)),
                    self.assertRaises(SessionExpired) as raised,
                ):
                    self.job.run_local_task("mirror_corridor", ui, Mock(), record_failure=True)
                self.assertIs(raised.exception, error)
                run.assert_called_once_with(ui)
                self.assertEqual(home.call_count, int(during_home))

    def test_exploration_reads_the_limit_beside_a_bright_slash_edge(self):
        try:
            import cv2

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, exploration
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        image = ROOT / "tests" / "images" / "dotabyss_exploration_attempts.png"
        frame = cv2.imread(str(image))
        self.assertIsNotNone(frame)
        label = (0, 0, 63, 18)
        ui = common.BattleUI(None)
        self.assertEqual(exploration._read_attempts(ui, frame, label), (2, 3))
        self.assertIsNone(exploration._read_attempts(ui, frame[:, :-1], label))

    def test_exploration_checks_the_shared_limit_before_looking_for_green_rewards(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, exploration, numbers
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        glyphs = numbers._number_glyphs()

        def list_frame(remaining, limit):
            frame = np.zeros((720, 1280, 3), dtype=np.uint8)
            frame[558:576, 367:412] = (70, 49, 58)
            frame[650:655, 10:1270] = 180  # A single viewport containing the complete list.
            for name, x, y in (("exploration_list", 107, 23), ("exploration_reward_label", 482, 99),
                               ("exploration_attempt_label", 304, 558)):
                asset = common.template(name)
                height, width = asset.shape[:2]
                frame[y:y + height, x:x + width] = asset
            for value, x, width in ((remaining, 378, 8), ("/", 387, 5), (limit, 394, 8)):
                if value is None:
                    continue
                glyph = cv2.resize(glyphs[str(value)].astype(np.uint8), (width, 11),
                                   interpolation=cv2.INTER_NEAREST_EXACT)
                frame[562:573, x:x + width][glyph > 0] = 255
            return frame

        button = (337, 529, 51, 24)
        for remaining, limit, green_available, expected, should_scan, should_start in (
            (0, 6, False, "skipped", False, False),
            (1, 6, True, "skipped", False, False),
            (6, 6, True, "skipped", False, False),
            (None, 6, True, "skipped", False, False),
            (0, 3, True, "done", False, False),
            (1, 3, False, "skipped", True, False),
            (1, 3, True, "done", True, True),
        ):
            with self.subTest(remaining=remaining, limit=limit, green_available=green_available):
                device = Mock()
                device.park_cursor.return_value = False
                device.screenshot.return_value = list_frame(remaining, limit)
                elapsed = 0.0

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def complete_green_quest(_ui, _button):
                    device.screenshot.return_value = list_frame(0, 3)

                quest = (button, (remaining, limit)) if green_available else None
                with (
                    patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance),
                    patch.object(exploration, "_green_start", return_value=quest) as scan,
                    patch.object(exploration, "_start_quest", side_effect=complete_green_quest) as start,
                ):
                    ui = common.BattleUI(device)
                    self.assertEqual(exploration.run(ui), expected)

                if should_scan:
                    scan.assert_called()
                else:
                    scan.assert_not_called()
                if should_start:
                    start.assert_called_once_with(ui, button)
                else:
                    start.assert_not_called()
                device.click.assert_not_called()
                device.swipe.assert_not_called()

    def test_exploration_prefers_skip_and_requires_a_verified_sortie_layout(self):
        try:
            import cv2
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, exploration
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def place(frame, name, x, y):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        place(frame, "exploration_detail", 560, 33)
        place(frame, "exploration_green_detail", 962, 174)
        ui = common.BattleUI(None)

        skip = frame.copy()
        place(skip, "exploration_skip", 588, 635)
        place(skip, "exploration_sortie", 821, 635)
        self.assertEqual(exploration._detail_action(ui, skip), ("skip", (588, 635, 105, 27)))

        skip[624:679, 548:716] = 0
        small_caption = cv2.resize(common.template("exploration_skip"), None, fx=.94, fy=.94,
                                   interpolation=cv2.INTER_AREA)
        height, width = small_caption.shape[:2]
        skip[636:636 + height, 589:589 + width] = small_caption
        self.assertEqual(exploration._detail_action(ui, skip), ("skip", (588, 635, 105, 27)))

        place(frame, "exploration_no_skip_cancel", 474, 634)
        place(frame, "exploration_sortie", 716, 635)
        self.assertEqual(exploration._detail_action(ui, frame), ("no_skip", (716, 635, 58, 28)))

        frame[624:679, 459:632] = 0
        self.assertEqual(exploration._detail_action(ui, frame), (None, None))

    def test_exploration_skip_confirmation_accepts_both_button_types(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, exploration
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        prompt = common.template("exploration_skip_prompt")
        prompt_area = (slice(240, 240 + prompt.shape[0]), slice(494, 494 + prompt.shape[1]))
        ui = common.BattleUI(None)
        confirmations = []
        for name, x, y in (("exploration_confirm_skip", 694, 488), ("interception_skip_confirm_alt", 690, 484)):
            with self.subTest(button=name):
                button = common.template(name)
                button_area = (slice(y, y + button.shape[0]), slice(x, x + button.shape[1]))
                frame = np.zeros((720, 1280, 3), dtype=np.uint8)
                frame[button_area] = button
                self.assertIsNone(exploration._skip_confirmation_button(ui, frame))

                frame[prompt_area] = prompt
                self.assertEqual(exploration._skip_confirmation_button(ui, frame), (694, 488, 98, 26))
                confirmations.append(frame)

                dim_button = frame.copy()
                dim_button[button_area] //= 2
                self.assertIsNone(exploration._skip_confirmation_button(ui, dim_button))
                dim_prompt = frame.copy()
                dim_prompt[prompt_area] //= 2
                self.assertIsNone(exploration._skip_confirmation_button(ui, dim_prompt))

        elapsed = 0.0
        capture_count = 0
        receipt = np.zeros((720, 1280, 3), dtype=np.uint8)
        device = Mock()
        device.park_cursor.return_value = False

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def capture():
            # The first tap is ignored; alternating variants must keep the control stable.
            nonlocal capture_count
            capture_count += 1
            return receipt if device.click.call_count >= 2 else confirmations[capture_count % 2]

        device.screenshot.side_effect = capture
        ui = common.BattleUI(device)
        with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance):
            result = ui.navigate(lambda frame: exploration._skip_confirmation_button(ui, frame),
                                 lambda frame: frame is receipt, description="跳过结算", submit=True)
        self.assertIs(result, receipt)
        self.assertEqual(device.click.call_args_list, [call(743, 501), call(743, 501)])

    def test_idle_reward_recognizes_the_partly_filled_chest_from_both_anchors(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, idle
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for name, x, y in (("idle_chest_open_gems", 1134, 615), ("idle_chest_open_body", 1154, 648)):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        ui = common.BattleUI(None)
        self.assertEqual(idle._chest(ui, frame), ("filled", idle.OPEN_CHEST_BUTTON))
        frame[650:681, 1114:1147] = (0, 240, 252)
        self.assertEqual(idle._chest(ui, frame), ("filled", idle.OPEN_CHEST_BUTTON))
        frame[644:687, 1150:1201] = 0
        self.assertEqual(idle._chest(ui, frame), (None, None))

    def test_idle_chest_can_settle_directly_to_home_after_auto_dismantling(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, idle
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def place(frame, name, x, y):
            template = common.template(name)
            height, width = template.shape[:2]
            frame[y:y + height, x:x + width] = template

        home = np.zeros((720, 1280, 3), dtype=np.uint8)
        place(home, "common_home_active", 101, 640)
        place(home, "idle_chest_closed", 1110, 620)
        dismantle = home // 3
        place(dismantle, "common_disassembly", 558, 31)
        place(dismantle, "idle_dismantle_settings", 379, 138)
        place(dismantle, "idle_dismantle_confirm", 650, 623)
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        device = Mock()
        device.screenshot.side_effect = lambda: dismantle if device.click.call_count and elapsed < 10 else home
        with (
            patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance),
            patch.object(idle, "sleep", advance),
        ):
            self.assertEqual(idle.run(common.BattleUI(device)), "done")

        self.assertEqual(device.click.call_args_list, [call(1148, 644), call(743, 650)])

    def test_short_mission_receipt_is_dismissible_during_claim_and_recovery(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import claims, common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for name, x, y in (("claims_receipt_title", 558, 172), ("claims_receipt_body", 454, 249),
                           ("claims_ok", 618, 495)):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        ui = common.BattleUI(None)
        self.assertEqual(claims._receipt_ok(ui, frame), (618, 495, 45, 31))
        self.assertEqual(ui._recovery_button(frame), (618, 495, 45, 31))

    def test_missions_retry_only_while_the_same_rewards_are_claimable(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import claims, common
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def place(frame, name, x, y):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        page = np.zeros((720, 1280, 3), dtype=np.uint8)
        place(page, "common_back", 14, 12)
        place(page, "claims_mission_title", 105, 18)
        active = page.copy()
        active[155:184, 620:930] = 230
        place(active, "claims_mission_item", 1119, 206)
        place(active, "claims_bulk", 1058, 550)
        done = page.copy()
        place(done, "claims_bulk_disabled", 1058, 550)
        receipt = active // 3
        place(receipt, "claims_receipt_title", 558, 172)
        place(receipt, "claims_ok", 618, 495)

        for item_changed in (False, True):
            with self.subTest(item_changed=item_changed):
                elapsed = 0.0
                scene = "list"
                device = Mock()

                def clock_step(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                def screenshot():
                    if scene == "receipt":
                        return receipt
                    if scene == "done":
                        return done
                    frame = active.copy()
                    frame[238, 1052, 0] = device.screenshot.call_count % 251
                    if item_changed and device.click.call_count:
                        frame[160:171, 630:675] = 20
                    return frame

                def click(*_):
                    nonlocal scene
                    if device.click.call_count == 2 and not item_changed:
                        scene = "receipt"
                    elif scene == "receipt":
                        scene = "done"

                device.screenshot.side_effect = screenshot
                device.click.side_effect = click
                with (
                    patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", clock_step),
                    patch.object(claims, "sleep", clock_step),
                ):
                    ui = common.BattleUI(device)
                    if item_changed:
                        with self.assertRaisesRegex(common.BattleError, "点击 1 次"):
                            claims.claim_missions(ui)
                        self.assertEqual(device.click.call_args_list, [call(1128, 563)])
                    else:
                        self.assertEqual(claims.claim_missions(ui), "done")
                        self.assertEqual(device.click.call_args_list, [call(1128, 563), call(1128, 563), call(640, 510)])

    def test_battle_event_claims_activity_missions_after_spending_or_running_out_of_stamina(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import event
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        ui = Mock()
        stage = (True, 1169, 439, 40)
        for available, spend, expected in ((False, False, "skipped"), (True, False, "done"), (True, True, "done")):
            with self.subTest(available=available, spend=spend):
                actions = Mock()
                stages = [stage, None] if spend else [None]
                amounts = [50, 10] if spend else [10]
                with (
                    patch.object(event, "_open_battle_event", return_value=object() if available else None),
                    patch.object(event, "_event_stamina", side_effect=amounts),
                    patch.object(event, "_pick_stamina_stage", side_effect=stages),
                    patch.object(event, "_run_stage", actions.spend),
                    patch.object(event, "_settle_event", actions.settle),
                    patch.object(event, "claim_activity_missions", actions.claim),
                ):
                    self.assertEqual(event.run(ui), expected)
                order = [call.spend(ui, stage), call.settle(ui, 50)] if spend else []
                if available:
                    order.append(call.claim(ui))
                self.assertEqual(actions.method_calls, order)

    def test_free_pack_confirms_only_matching_product_at_zero_dmm_points(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, free_pack, numbers
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        glyphs = numbers._number_glyphs()
        receipt = np.zeros((720, 1280, 3), dtype=np.uint8)
        for name, x, y in (("free_pack_receipt", 561, 45), ("free_pack_receipt_ok", 603, 623)):
            anchor = common.template(name)
            height, width = anchor.shape[:2]
            receipt[y:y + height, x:x + width] = anchor
        for amount, product, currency, can_claim in (
            ("0", True, True, True),
            ("500", True, True, False),
            ("0", False, True, False),
            ("0", True, False, False),
        ):
            with self.subTest(amount=amount, product=product, currency=currency):
                frame = np.zeros((720, 1280, 3), dtype=np.uint8)
                anchors = [("title", 557, 30), ("purchase", 653, 630), ("cancel", 449, 630)]
                if product:
                    anchors.append(("product", 497, 86))
                if currency:
                    anchors.append(("currency", 889 - 16 * (len(amount) - 1), 574))
                for name, x, y in anchors:
                    template = common.template(f"free_pack_dialog_{name}")
                    height, width = template.shape[:2]
                    frame[y:y + height, x:x + width] = template
                for index, digit in enumerate(amount):
                    left = 1067 - 16 * (len(amount) - 1 - index)
                    frame[579:595, left:left + 12] = glyphs[digit][..., None] * 255

                device = Mock()
                device.screenshot.side_effect = lambda: receipt if device.click.call_count else frame
                elapsed = 0.0

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                with patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance):
                    if can_claim:
                        free_pack._confirm_purchase(common.BattleUI(device))
                        device.click.assert_called_once_with(741, 649)
                    else:
                        with self.assertRaises(free_pack.BattleError) as error:
                            free_pack._confirm_purchase(common.BattleUI(device))
                        self.assertEqual(error.exception.status, "blocked")
                        device.click.assert_called_once_with(537, 649)

    def test_free_pack_hidden_from_a_loaded_daily_page_succeeds_without_buying(self):
        try:
            import numpy as np

            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, free_pack, numbers
        except ImportError as exc:
            self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")

        def place(frame, name, x, y):
            asset = common.template(name)
            height, width = asset.shape[:2]
            frame[y:y + height, x:x + width] = asset

        loading = np.zeros((720, 1280, 3), dtype=np.uint8)
        place(loading, "free_pack_catalog_title", 520, 20)
        place(loading, "free_pack_daily_active", 504, 98)
        loading[146:356, 1240:1245] = 220

        paid_only = loading.copy()
        glyphs = numbers._number_glyphs()
        for x in (623, 959):
            paid_only[393:418, x:x + 228] = (0, 200, 252)
            place(paid_only, "free_pack_price_label", x, 393)
            for i, digit in enumerate("500"):
                left = x + 174 + 16 * i
                glyph = glyphs[digit]
                paid_only[398:414, left:left + 12][glyph] = 0

        unknown_free = paid_only.copy()
        place(unknown_free, "free_pack_listed_price", 288, 393)
        scrolled = paid_only.copy()
        scrolled[146:356, 1240:1245] = 0
        scrolled[204:414, 1240:1245] = 220

        for name, frame, expected in (
            ("hidden", paid_only, "done"), ("loading", loading, "wrong_scene"),
            ("unrecognized zero-point offer", unknown_free, "wrong_scene"), ("scrolled", scrolled, "done"),
        ):
            with self.subTest(name=name):
                device = Mock()
                device.screenshot.return_value = frame
                device.swipe.side_effect = lambda *_: setattr(device.screenshot, "return_value", paid_only)
                elapsed = 0.0

                def advance(seconds):
                    nonlocal elapsed
                    elapsed += seconds

                with (
                    patch.object(common, "monotonic", lambda: elapsed), patch.object(common, "sleep", advance),
                    patch.object(free_pack, "_open_daily_packs", return_value=frame),
                ):
                    ui = common.BattleUI(device)
                    if expected == "done":
                        self.assertEqual(free_pack.run(ui), "done")
                    else:
                        with self.assertRaises(common.BattleError) as error:
                            free_pack.run(ui)
                        self.assertEqual(error.exception.status, expected)
                device.click.assert_not_called()
                self.assertEqual(device.swipe.call_count, int(name == "scrolled"))

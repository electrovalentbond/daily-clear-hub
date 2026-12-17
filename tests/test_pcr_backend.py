import importlib
import io
import json
import re
import subprocess
import sys
import unittest
from contextlib import contextmanager, nullcontext, redirect_stdout
from dataclasses import replace
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import yaml

from core import pcr_automas_job
from core.config_loader import PROJECT_ROOT, GameConfig
from core.pcr_backend import check_pcr, run_pcr


class TestPCRBackend(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        for relative in ("daily_task.py", "pcrscript/runtime.py", "images/btn_ok.png"):
            asset = self.project / relative
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.touch()
        self.python = self.project / "python.exe"
        self.python.touch()
        self.adb = self.project / "adb.exe"
        self.adb.touch()
        self.config = self.project / "daily_config.yml"
        self.config.write_text(yaml.safe_dump({
            "Extra": {"adb_path": "adb.exe", "adb_serial": "emulator-5554"},
            "Task": {1: [["schedule"], ["get_quest_reward"], ["get_gift", True]]},
        }), encoding="utf-8")
        self.game = GameConfig("公主连结", True, "pcr_script", 120, {
            "executable": str(self.python), "project_dir": str(self.project), "pcr_config": str(self.config),
        })

    def test_preflight_requires_assets_and_one_task_group(self):
        check_pcr(self.game)
        self.config.write_text("Task: {1: [[schedule]], 2: [[get_gift]]}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "保留一组"):
            check_pcr(self.game)
        (self.project / "images/btn_ok.png").unlink()
        with self.assertRaisesRegex(ValueError, "缺少 images/btn_ok.png"):
            check_pcr(self.game)

    def runner(
        self, status="complete", task_status="complete", *, verified=True, code=0, omit_json=False, reasons=None,
        error_output="", extra_output="",
    ):
        def run_command(command, cwd, timeout, *, stdout, stderr):
            self.assertEqual([
                str(self.python), "-X", "utf8", "-u", "daily_task.py", "--config", str(self.config),
            ], command)
            self.assertEqual(self.project, cwd)
            self.assertEqual(120, timeout)
            report = {
                "status": status, "verified": verified, "counts": {task_status: 1},
                "tasks": [{"task": "schedule", "index": 1, "status": task_status, "reasons": reasons}],
            }
            stdout.write("进入游戏首页\r\n".encode("utf-8"))
            stdout.write(extra_output.encode("utf-8"))
            if not omit_json:
                stdout.write(json.dumps(report, indent=2).encode("utf-8"))
            stderr.write(error_output.encode("utf-8"))
            return code

        return run_command

    def test_daily_history_keeps_failures_incomplete_records_and_game_state(self):
        runs = self.project / "cache/daily/runs"

        def record(index, *, state="finished", errors=0, status="complete", task_status="complete"):
            path = runs / f"20261217-113513-18968-{index:06x}"
            path.mkdir(parents=True)
            (path / "status.json").write_text(json.dumps(dict(name="daily", state=state, errors=errors)))
            task = dict(task="quick_clean", status=task_status)
            summary = dict(status=status, verified=status == "complete", tasks=[task])
            (path / "summary.json").write_text(json.dumps(summary))
            (path / "frame-01.png").touch()
            return path

        success = record(1)
        legacy = record(2, status="finished", task_status="finished")
        kept = [record(3, state="failed"), record(4, errors=1), record(5, state="running"),
                record(6, status="partial"), record(7, task_status="error"), record(8), record(9)]
        (kept[-2] / "incident-113737-abcd").mkdir()
        (kept[-1] / "summary.json").write_text("{")
        state = runs.parent / "revival_state"
        state.mkdir()
        (state / "journal.json").touch()
        with self.assertRaises(ValueError):
            run_pcr(self.game, self.runner(code=2), log=lambda _: None)
        self.assertTrue(success.exists())
        run_pcr(self.game, self.runner(), log=lambda _: None)
        self.assertFalse(success.exists())
        self.assertFalse(legacy.exists())
        self.assertTrue(all((item / "frame-01.png").exists() for item in kept))
        self.assertTrue((state / "journal.json").is_file())

    def test_checks_terminal_verification_and_surfaces_task_states(self):
        for status in ("complete", "already_complete", "unavailable"):
            with self.subTest(status=status), redirect_stdout(io.StringIO()) as output:
                run_pcr(self.game, self.runner(task_status=status))
                self.assertIn(f"schedule  {status}", output.getvalue())

    def test_does_not_trust_zero_exit_or_inconsistent_report(self):
        for kwargs in (
            {"status": "finished", "task_status": "finished", "verified": False},
            {"status": "partial", "task_status": "partial", "code": 2},
            {"task_status": "cancelled"},
            {"code": 1},
            {"omit_json": True},
        ):
            with self.subTest(kwargs=kwargs), redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                run_pcr(self.game, self.runner(**kwargs))

    def test_timeout_propagates(self):
        def run_command(command, cwd, timeout, *, stdout, stderr):
            stdout.write("[剧情活动] 复刻批量扫荡：正在核对困难关卡\n".encode("utf-8"))
            stderr.write("等待前置数据下载\n".encode("utf-8"))
            raise subprocess.TimeoutExpired(command, timeout)

        messages = []
        with self.assertRaises(subprocess.TimeoutExpired):
            run_pcr(self.game, run_command, log=messages.append)
        self.assertEqual(messages, [
            "pcr-script 输出：[剧情活动] 复刻批量扫荡：正在核对困难关卡",
            "pcr-script 错误：等待前置数据下载",
        ])

    def test_failed_task_shows_upstream_reason(self):
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(ValueError):
            run_pcr(self.game, self.runner("partial", "blocked", verified=False, reasons=["找不到日程表入口"]))
        self.assertIn("schedule 失败原因：找不到日程表入口", output.getvalue())

    def test_missing_report_shows_last_upstream_output(self):
        with redirect_stdout(io.StringIO()) as output, self.assertRaisesRegex(ValueError, "未返回最终 JSON"):
            run_pcr(self.game, self.runner(omit_json=True))
        self.assertIn("pcr-script 输出：进入游戏首页", output.getvalue())

    def test_startup_crash_logs_the_stderr_exception_and_hides_url_credentials(self):
        error = "Traceback (most recent call last):\nConnectionError: http://name:pw@localhost:8080\n"
        error += "\nThe above exception was the direct cause of the following exception:\n"
        error += "MasterDataError: 无法更新任务前置数据库\n"
        messages = []
        with self.assertRaisesRegex(ValueError, "未返回最终 JSON.*退出码 1"):
            run_pcr(
                self.game, self.runner(omit_json=True, code=1, error_output=error), log=messages.append,
            )
        self.assertIn("pcr-script 错误：ConnectionError: http://<已隐藏>@localhost:8080", messages)
        self.assertIn("pcr-script 错误：MasterDataError: 无法更新任务前置数据库", messages)
        self.assertNotIn("name:pw", "\n".join(messages))

    def test_stderr_cannot_replace_stdout_report(self):
        messages = []
        run_pcr(self.game, self.runner(error_output='\n{"status":"error"}\n'), log=messages.append)
        self.assertIn("  schedule  complete", messages)

    def test_sweep_diagnostics_are_logged_with_a_valid_task_report(self):
        messages = []
        diagnostic = "[剧情活动] 复刻批量扫荡：列表只核实到 3/5 个困难关卡的剩余次数，改为逐关扫荡"
        boss = "[剧情活动] 复刻高难首领（前篇）：高难首领详情未识别到单次扫荡按钮"
        story = "[剧情活动] 剧情困难扫荡：开始核对 H-1～H-3"
        counts = "[剧情活动] 一键扫荡 活动关卡H-1 × 3"
        output = "\r\n".join((diagnostic, boss, story, counts, ""))
        run_pcr(self.game, self.runner(extra_output=output), log=messages.append)
        self.assertEqual(messages.count(f"pcr-script 输出：{story}"), 1)
        self.assertEqual(messages.count(f"pcr-script 输出：{counts}"), 1)
        self.assertEqual(messages.count(f"pcr-script 输出：{diagnostic}"), 1)
        self.assertEqual(messages.count(f"pcr-script 输出：{boss}"), 1)
        self.assertIn("  schedule  complete", messages)

    def test_sweep_progress_arrives_before_the_script_finishes(self):
        arrived = Event()
        messages = []
        diagnostic = "[剧情活动] 复刻批量扫荡：打开确认页"

        def log(message):
            messages.append(message)
            if message == f"pcr-script 输出：{diagnostic}":
                arrived.set()

        def run_command(command, cwd, timeout, *, stdout, stderr):
            line = (diagnostic + "\r\n").encode("utf-8")
            stdout.write(line[:3])
            stdout.write(line[3:])
            self.assertTrue(arrived.wait(2))
            return self.runner()(command, cwd, timeout, stdout=stdout, stderr=stderr)

        run_pcr(self.game, run_command, log=log)
        self.assertEqual(messages, [f"pcr-script 输出：{diagnostic}", "  schedule  complete"])

    def test_individual_rejects_multiple_tasks_before_launch(self):
        run_command = Mock()
        with self.assertRaisesRegex(ValueError, "恰好包含一项"):
            run_pcr(self.game, run_command, individual=True)
        run_command.assert_not_called()

    def test_individual_legacy_finished_requires_clean_exit_and_matching_task(self):
        game = replace(self.game, options={
            **self.game.options,
            "_pcr_runtime_config": {"Task": {1: [["quick_clean", 1]]}},
        })

        def execute(task="quick_clean", code=0, verified=False):
            def run_command(command, cwd, timeout, *, stdout, stderr):
                self.assertEqual(command[:6], [
                    str(self.python), "-X", "utf8", "-u",
                    str(PROJECT_ROOT / "core" / "pcr_automas_job.py"), "--config",
                ])
                self.assertTrue(Path(command[-1]).is_absolute())
                config = yaml.safe_load(Path(command[-1]).read_text(encoding="utf-8"))
                self.assertEqual(config["Task"], {1: [["quick_clean", 1]]})
                self.assertEqual((cwd, timeout), (self.project, 120))
                stdout.write(json.dumps({
                    "status": "finished", "verified": verified,
                    "tasks": [{"task": task, "status": "finished"}],
                }).encode("utf-8"))
                return code

            return run_command

        messages = []
        run_pcr(game, execute(), individual=True, log=messages.append)
        self.assertIn("执行结束，结果未核验", "\n".join(messages))
        with self.assertRaisesRegex(ValueError, "不匹配"):
            run_pcr(game, execute(task="arena"), individual=True, log=messages.append)
        for run_command in (execute(code=2), execute(verified=True)):
            with self.assertRaisesRegex(ValueError, "未全部核实完成"):
                run_pcr(game, run_command, individual=True, log=messages.append)


class TestPCRIndividualJob(unittest.TestCase):
    class EventUIError(RuntimeError):
        pass

    def setUp(self):
        self.enterContext(patch.dict(sys.modules, {
            "pcrscript.game_ui.screen": SimpleNamespace(EventUIError=self.EventUIError),
        }))

    def test_schedule_searches_below_notification_rows(self):
        notifications, schedule = object(), object()
        ui = Mock(last=notifications, spec=["scrollbar_bounds", "scrollbar", "last"])
        ui.scrollbar_bounds.return_value = (98, 222)
        task = SimpleNamespace(book=lambda _: True, completion=lambda view: (0, 7) if view is schedule else None, ui=ui)

        def scroll(screen, roi, direction, *, reached, content_distance, content_roi):
            self.assertIs(screen, notifications)
            self.assertEqual(roi, (769, 97, 784, 445))
            self.assertLess(content_distance, roi[3] - roi[1])
            self.assertEqual(content_roi, (195, 97, 765, 445))
            self.assertFalse(reached(notifications))
            if direction < 0:
                return False
            ui.last = schedule
            return reached(schedule)

        ui.scrollbar.side_effect = scroll
        self.assertIs(pcr_automas_job.restore_schedule_counter(task, notifications), schedule)
        self.assertEqual([item.args[2] for item in ui.scrollbar.call_args_list], [-1, 1])

    def test_schedule_stops_scrolling_when_book_or_track_is_unverified(self):
        for book, track in ((False, (98, 222)), (True, None)):
            with self.subTest(book=book, track=track):
                screen = object()
                ui = Mock(last=screen)
                ui.scrollbar_bounds.return_value = track
                task = SimpleNamespace(book=lambda _: book, completion=lambda _: None, ui=ui)
                self.assertIs(pcr_automas_job.restore_schedule_counter(task, screen), screen)
                ui.scrollbar.assert_not_called()

    def test_schedule_drags_verified_thumb_if_the_list_body_does_not_move(self):
        settlement, latest, counted = object(), object(), object()
        ui = Mock(last=settlement)
        ui.scrollbar_bounds.return_value = (229, 353)
        task = SimpleNamespace(book=lambda _: True, completion=lambda view: (7, 7) if view is counted else None, ui=ui)

        def scroll(view, track, direction, *, reached, content_distance, content_roi):
            self.assertEqual(direction, -1)
            if content_distance is not None:
                self.assertIs(view, settlement)
                ui.last = latest
                raise self.EventUIError("列表后台滑动未生效")
            self.assertIs(view, latest)
            ui.last = counted
            return reached(counted)

        ui.scrollbar.side_effect = scroll
        self.assertIs(pcr_automas_job.restore_schedule_counter(task, settlement), counted)
        self.assertEqual([call.kwargs["content_distance"] for call in ui.scrollbar.call_args_list], [220, None])

    def test_locked_settlement_returns_latest_frame_for_another_poll(self):
        settlement, latest = object(), object()
        ui = Mock(last=latest)
        ui.scrollbar_bounds.return_value = (229, 353)
        ui.scrollbar.side_effect = self.EventUIError("列表后台滑动未生效")
        task = SimpleNamespace(book=lambda _: True, completion=lambda _: None, ui=ui)

        self.assertIs(pcr_automas_job.restore_schedule_counter(task, settlement), latest)
        self.assertEqual(ui.scrollbar.call_count, 2)
        ui.scrollbar.side_effect = self.EventUIError("模拟器截图失败")
        with self.assertRaisesRegex(self.EventUIError, "模拟器截图失败"):
            pcr_automas_job.restore_schedule_counter(task, latest)

    def test_registers_hub_tasks_in_the_individual_worker(self):
        class ADBDriver:
            adb_path = "adb.exe"
            device_name = "emulator-5556"

        for task_name, module, class_name in (
            ("claim_alchemy_reward", "core.pcr_alchemy_reward", "ClaimAlchemyReward"),
            ("claim_gourmet_rewards", "core.pcr_gourmet_rewards", "ClaimGourmetRewards"),
            ("sweep_revival_hard", "core.pcr_revival_sweep", "SweepRevivalHard"),
            ("sweep_very_hard_boss", "core.pcr_vh_sweep", "SweepVeryHardBoss"),
        ):
            with self.subTest(task=task_name):
                task_class = type(class_name, (), {})
                registered = {}

                def register(name, *, requires_home):
                    self.assertTrue(requires_home)
                    return lambda cls: registered.setdefault(name, cls)

                report = {"status": "complete", "verified": True, "tasks": [{"task": task_name, "status": "complete"}]}
                config = {"Task": {1: [[task_name]]}, "Extra": {"adb_serial": "emulator-5556"}}
                runtime = SimpleNamespace(
                    load_config=Mock(return_value=config), print_report=Mock(), run_script=Mock(return_value=report),
                    select_driver=Mock(return_value=ADBDriver()), summarize_daily=Mock(),
                )
                modules = {
                    module: SimpleNamespace(**{class_name: task_class}),
                    "core.pcr_revival_parts": SimpleNamespace(install_revival_navigation=Mock()),
                    "core.pcr_startup": SimpleNamespace(install_startup_compatibility=Mock()),
                    "pcrscript.driver": SimpleNamespace(ADBDriver=ADBDriver),
                    "pcrscript.run_session": SimpleNamespace(RunSession=lambda _: nullcontext(), daily_result=Mock()),
                    "pcrscript.runtime": runtime,
                    "pcrscript.tasks": SimpleNamespace(TimeLimitTask=type("TimeLimitTask", (), {}),
                                                       find_taskclass=registered.get, register=register),
                }
                with (
                    patch.dict(sys.modules, modules),
                    patch.object(sys, "path", sys.path.copy()),
                    patch.object(pcr_automas_job.subprocess, "run"),
                ):
                    pcr_automas_job.main(["--config", "daily_config.yml"])
                self.assertIs(registered[task_name], task_class)
                modules["core.pcr_startup"].install_startup_compatibility.assert_called_once_with()
                runtime.run_script.assert_called_once_with(config)
                runtime.print_report.assert_called_once_with(report)

    def test_schedule_failure_report_is_printed_before_session_exit(self):
        class ADBDriver:
            adb_path = "adb.exe"
            device_name = "emulator-5556"

        class Schedule:
            pass

        @contextmanager
        def failed_session(_):
            yield
            raise SystemExit(1)

        report = {"status": "error", "verified": False, "tasks": [{"task": "schedule", "status": "error"}]}
        runtime = SimpleNamespace(
            load_config=Mock(return_value={"Task": {1: [["schedule"]]}, "Extra": {"adb_serial": "emulator-5556"}}),
            print_report=Mock(side_effect=SystemExit(2)),
            run_script=Mock(return_value=report),
            select_driver=Mock(return_value=ADBDriver()),
            summarize_daily=Mock(),
        )
        modules = {
            "core.pcr_revival_parts": SimpleNamespace(install_revival_navigation=Mock()),
            "core.pcr_startup": SimpleNamespace(install_startup_compatibility=Mock()),
            "pcrscript.driver": SimpleNamespace(ADBDriver=ADBDriver),
            "pcrscript.run_session": SimpleNamespace(RunSession=failed_session, daily_result=Mock()),
            "pcrscript.runtime": runtime,
            "pcrscript.tasks": SimpleNamespace(TimeLimitTask=type("TimeLimitTask", (), {}), find_taskclass=lambda _: Schedule),
        }
        with (
            patch.dict(sys.modules, modules),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(pcr_automas_job.subprocess, "run"),
            self.assertRaises(SystemExit) as exit_status,
        ):
            pcr_automas_job.main(["--config", "profile.yml"])
        self.assertEqual(exit_status.exception.code, 1)
        self.assertIs(Schedule.restore_counter, pcr_automas_job.restore_schedule_counter)
        runtime.print_report.assert_called_once_with(report)

    def test_only_empty_temporal_results_are_converted_to_unavailable(self):
        class ADBDriver:
            adb_path = "adb.exe"
            device_name = "emulator-5554"

        class TimeLimitTask:
            pass

        task = "event"
        config = {"Task": {1: [[task]]}, "Extra": {"adb_serial": ADBDriver.device_name}}
        empty = {"status": "finished", "verified": False, "tasks": []}
        unavailable = {
            "status": "complete", "verified": True,
            "tasks": [{"task": task, "status": "unavailable"}],
        }
        for task_class, expected in ((TimeLimitTask, unavailable), (object, empty)):
            with self.subTest(task_class=task_class):
                result_writer = Mock()
                runtime = SimpleNamespace(
                    load_config=Mock(return_value=config),
                    print_report=Mock(),
                    run_script=Mock(return_value=empty),
                    select_driver=Mock(return_value=ADBDriver()),
                    summarize_daily=Mock(return_value=unavailable),
                )
                modules = {
                    "core.pcr_revival_parts": SimpleNamespace(install_revival_navigation=Mock()),
                    "core.pcr_startup": SimpleNamespace(install_startup_compatibility=Mock()),
                    "pcrscript.driver": SimpleNamespace(ADBDriver=ADBDriver),
                    "pcrscript.run_session": SimpleNamespace(
                        RunSession=Mock(return_value=nullcontext()), daily_result=result_writer,
                    ),
                    "pcrscript.runtime": runtime,
                    "pcrscript.tasks": SimpleNamespace(
                        TimeLimitTask=TimeLimitTask, find_taskclass=Mock(return_value=task_class),
                    ),
                }
                with (
                    patch.dict(sys.modules, modules),
                    patch.object(sys, "path", sys.path.copy()),
                    patch.object(pcr_automas_job.subprocess, "run") as adb,
                ):
                    pcr_automas_job.main(["--config", "profile.yml"])
                adb.assert_called_once_with(
                    ["adb.exe", "-s", "emulator-5554", "shell", "monkey", "-p", "com.bilibili.priconne", "1"],
                    stdin=subprocess.DEVNULL, check=True, timeout=15,
                )
                runtime.run_script.assert_called_once_with(config)
                runtime.print_report.assert_called_once_with(expected)
                if expected is unavailable:
                    result_writer.assert_called_once_with(unavailable)
                else:
                    result_writer.assert_not_called()


class TestAlchemyReward(unittest.TestCase):
    class UIError(RuntimeError):
        pass

    class Screen:
        def __init__(self, *items, story=False):
            self.items = items
            self.image = object()
            self.story = story

        def find(self, pattern, roi, exact=False):
            search = re.fullmatch if exact else re.search
            left, top, right, bottom = roi
            return next(((x, y) for text, x, y in self.items
                         if left <= x <= right and top <= y <= bottom and search(pattern, text)), None)

        def battle_dialogue(self):
            return self.story

        def text(self, roi):
            left, top, right, bottom = roi
            return " ".join(text for text, x, y in self.items if left <= x <= right and top <= y <= bottom)

    def setUp(self):
        self.ui = Mock()
        self.skip = Mock()
        self.clock = Mock(side_effect=count(step=8).__next__)
        self.enterContext(patch.dict(sys.modules, {
            "pcrscript.game_ui.screen": SimpleNamespace(
                EventUI=lambda *_: self.ui, EventUIError=self.UIError, normalized=lambda text: text.replace(" ", ""),
            ),
            "pcrscript.run_session": SimpleNamespace(clock=SimpleNamespace(monotonic=self.clock, sleep=Mock())),
            "pcrscript.tasks": SimpleNamespace(BaseTask=MockTask),
            "pcrscript.templates": SimpleNamespace(ImageTemplate=Mock(return_value=self.skip)),
        }))
        self.alchemy = importlib.import_module("core.pcr_alchemy_reward")
        self.marker = self.enterContext(patch.object(self.alchemy, "dialogue_marker"))
        self.advance = self.enterContext(patch.object(self.alchemy, "story_advance", return_value=None))
        self.task = self.alchemy.ClaimAlchemyReward(SimpleNamespace(driver=object()))
        self.home = self.Screen(("我的主页", 80, 525), ("礼物", 910, 455), ("日程表", 765, 455), ("究极炼成", 616, 456))
        self.room = self.Screen(("究极炼成", 111, 32), ("相册", 614, 54), ("道具一览", 701, 53))
        self.story = self.Screen(("彩羽", 282, 404), ("小露易～彩羽也想学炼金术！", 299, 433), story=True)
        self.confirm = self.Screen(("是否跳过剧情？", 480, 235), ("取消", 362, 345), ("确定", 587, 345))
        self.receipt = self.Screen(("获得了特别装备炼成Pt×1000", 483, 376))
        self.skip.match.side_effect = lambda image: (901, 42) if image is self.story.image else None

    def queue_waits(self, *stages):
        stages = iter(stages)

        def wait(predicate, description, *, timeout, handle=None):
            for screen in next(stages):
                if predicate(screen):
                    return screen
                if handle:
                    handle(screen)
            raise self.UIError(f"{description}超时")

        self.ui.wait.side_effect = wait

    def test_claim_clicks_marker_once_and_requires_the_reward_toast(self):
        self.marker.return_value = (825, 172)
        unrelated = self.Screen(("获得了体力", 483, 376))
        self.queue_waits((self.home,), (self.room,), (self.room, unrelated, self.receipt))

        self.assertEqual(self.task.run(), {"status": "complete"})
        self.assertEqual([action.args[0] for action in self.ui.click.call_args_list], [(616, 456), (825, 172)])

    def test_no_dialogue_continues_without_clicking_anything_in_the_room(self):
        self.queue_waits((self.room,), (self.room, self.room, self.room))
        self.marker.return_value = None
        report = self.task.run()
        self.assertEqual(report["status"], "unavailable")
        self.ui.click.assert_not_called()

    def test_missing_reward_receipt_does_not_resubmit_the_dialogue(self):
        self.queue_waits((self.room,), (self.room,), (self.room,))
        self.marker.return_value = (825, 172)
        self.assertEqual(self.task.run()["status"], "blocked")
        self.ui.click.assert_called_once_with((825, 172), delay=.35)

    def test_skips_dialogue_after_marker_and_waits_for_reward(self):
        self.marker.return_value = (825, 172)
        unrelated = self.Screen(("确定炼成结果？", 480, 235), ("取消", 362, 345), ("确定", 587, 345))
        self.queue_waits(
            (self.room,), (self.room,),
            (self.story, self.story, unrelated, self.confirm, self.confirm, self.room, self.receipt),
        )

        self.assertEqual(self.task.run(), {"status": "complete"})
        self.assertEqual([action.args[0] for action in self.ui.click.call_args_list],
                         [(825, 172), (901, 42), (587, 345)])

    def test_entry_story_can_award_reward_without_clicking_another_marker(self):
        self.queue_waits((self.home,), (self.story, self.confirm, self.receipt))
        self.marker.return_value = (825, 172)

        self.assertEqual(self.task.run(), {"status": "complete"})
        self.assertEqual([action.args[0] for action in self.ui.click.call_args_list],
                         [(616, 456), (901, 42), (587, 345)])
        self.marker.assert_not_called()

    def test_ignored_skip_advances_visible_line_and_retries_skip_on_new_line(self):
        self.marker.return_value = (825, 172)
        next_line = self.Screen(("彩羽", 282, 404), ("玩法有点难呢。", 299, 433), story=True)
        self.skip.match.return_value = (901, 42)
        self.skip.match.side_effect = None
        self.advance.return_value = (780, 497)
        # The first repeated screenshot is too soon to conclude the skip failed.
        self.clock.side_effect = [0, 1, 2, 3, 5, 6, 8]
        self.queue_waits(
            (self.room,), (self.room,),
            (self.story, self.story, self.story, next_line, self.confirm, self.receipt),
        )

        self.assertEqual(self.task.run(), {"status": "complete"})
        self.assertEqual([action.args[0] for action in self.ui.click.call_args_list],
                         [(825, 172), (901, 42), (780, 497), (901, 42), (587, 345)])

    def test_unchanged_dialogue_has_bounded_advances_without_assuming_reward(self):
        self.marker.return_value = (825, 172)
        self.advance.return_value = (780, 497)
        self.queue_waits((self.room,), (self.room,), (self.story,) * 8)

        self.assertEqual(self.task.run()["status"], "blocked")
        self.assertEqual([action.args[0] for action in self.ui.click.call_args_list],
                         [(825, 172), (901, 42), (780, 497), (780, 497)])


class MockTask:
    def __init__(self, robot):
        self.robot = robot

    def task_options(self):
        return {}

    def report_progress(self, *args):
        pass

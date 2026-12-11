import importlib.util
import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from scripts import dmm_project


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"
NORMAL_TITLE = "ドットアビス"
X_TITLE = "ドットアビスX"
NORMAL_URI = "dmmgameplayer://play/game/dotabyss_cl/cl/win"
X_URI = "dmmgameplayer://dotabyss_x_cl/cl/general/game"


class TestDotAbyssTavernRestart(unittest.TestCase):
    def setUp(self):
        try:
            with patch.object(sys, "path", [str(PROJECT), *sys.path]):
                from battles import common, tavern_restart
        except ImportError as exc:
            if exc.name in {"numpy", "cv2"}:
                self.skipTest(f"Dot Abyss screenshot dependencies unavailable: {exc.name}")
            raise

        self.common = common
        self.restart = tavern_restart
        self.events = []
        self.elapsed = 0
        self.windows = [self.window(101, X_TITLE)]
        self.toolkit = SimpleNamespace(find_desktop_windows=lambda: self.windows)
        self.project = Path("Installed Dot Abyss Project")
        self.report = Mock()
        self.record_failure = Mock()
        self.attach = Mock(side_effect=self.attach_window)
        self.attached = {}
        self.uri = X_URI
        self.replacements = [self.window(303, NORMAL_TITLE), self.window(202, X_TITLE)]
        self.resolve = Mock(side_effect=self.resolve_uri)
        self.launch = Mock(side_effect=self.launch_uri)
        self.resolve_options = None
        for settings in (
            patch.multiple(tavern_restart, monotonic=lambda: self.elapsed, sleep=self.advance, run=self.play),
            patch.object(tavern_restart.subprocess, "run", self.resolve),
            patch.object(tavern_restart.os, "startfile", self.launch, create=True),
            patch.dict(tavern_restart.os.environ, {"DAILY_CLEAR_DOTABYSS_TAVERN_OPTIONS": ""}),
        ):
            settings.start()
            self.addCleanup(settings.stop)

    def advance(self, seconds):
        self.elapsed += seconds

    def window(self, hwnd, title, window_class="UnityWndClass"):
        return SimpleNamespace(hwnd=SimpleNamespace(value=hwnd), window_name=title, class_name=window_class)

    def attach_window(self, hwnd):
        self.events.append(("attach", hwnd))
        controller = SimpleNamespace(connected=True)

        def stop(package):
            self.events.append(("stop", hwnd, package))
            controller.connected = False
            return SimpleNamespace(job_id=1, failed=False)

        controller.post_stop_app = stop
        ui = SimpleNamespace(device=SimpleNamespace(hwnd=hwnd, ctrl=controller),
                             home=lambda: self.events.append(("home", hwnd)))
        self.attached[hwnd] = ui
        return ui

    def resolve_uri(self, command, **_options):
        product = command[command.index("-ResolveDotAbyssUri") + 1]
        self.events.append(("resolve", product))
        self.resolve_options = self.restart.os.environ.get("DAILY_CLEAR_DOTABYSS_TAVERN_OPTIONS")
        return SimpleNamespace(returncode=0, stdout=f"{self.uri}\n")

    def launch_uri(self, uri):
        self.events.append(("launch", uri))
        # The old handle still appears in Toolkit's snapshots after native stop.
        self.windows.extend(self.replacements)

    def play(self, ui, restart):
        self.assertIs(ui, self.attached[101])
        replacement = restart(ui)
        self.assertIs(replacement, self.attached[202])

    def run_pretask(self):
        self.restart.run_pretask(self.project, self.toolkit, self.attach, self.report, self.record_failure)

    def test_resolves_same_edition_before_stop_and_binds_only_the_fresh_handle(self):
        options = json.dumps({"DotAbyssTavernLaunch": {"shortcut": r"C:\Games & Stuff\Dot Abyss X.url"}})
        with patch.dict(self.restart.os.environ, {"DAILY_CLEAR_DOTABYSS_TAVERN_OPTIONS": options}):
            self.run_pretask()

        self.resolve.assert_called_once_with([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(self.project / "daily-clear-dmm.ps1"), "-Game", "dotabyss",
            "-ResolveDotAbyssUri", "dotabyss_x_cl",
        ], capture_output=True, encoding="utf-8", errors="replace", timeout=25, check=False)
        self.assertEqual(self.resolve_options, options)
        self.assertEqual(self.events, [
            ("attach", 101), ("resolve", "dotabyss_x_cl"), ("stop", 101, ""), ("launch", X_URI),
            ("attach", 202), ("home", 202), ("home", 202),
        ])
        self.assertFalse(self.attached[101].device.ctrl.connected)
        self.assertTrue(self.attached[202].device.ctrl.connected)
        self.report.assert_called_once_with("酒馆日常完成")
        self.record_failure.assert_not_called()

    def test_normal_edition_resolves_its_own_product_and_ignores_x(self):
        self.windows = [self.window(101, NORMAL_TITLE)]
        self.replacements = [self.window(303, X_TITLE), self.window(202, NORMAL_TITLE)]
        self.uri = NORMAL_URI
        self.run_pretask()

        self.assertEqual(self.events[:4], [
            ("attach", 101), ("resolve", "dotabyss_cl"), ("stop", 101, ""), ("launch", NORMAL_URI),
        ])
        self.assertEqual(self.attach.call_args_list, [call(101), call(202)])

    def test_mismatched_uri_leaves_original_window_open(self):
        self.uri = NORMAL_URI
        with self.assertRaises(self.common.BattleError) as error:
            self.run_pretask()

        self.assertEqual(error.exception.status, "blocked")
        self.assertEqual(self.events, [("attach", 101), ("resolve", "dotabyss_x_cl")])
        self.assertTrue(self.attached[101].device.ctrl.connected)
        self.launch.assert_not_called()
        self.record_failure.assert_called_once_with(self.attached[101])

    def test_opposite_edition_or_previous_handle_cannot_complete_rebind(self):
        self.replacements = [self.window(202, NORMAL_TITLE), self.window(404, X_TITLE, "OtherClass")]
        with self.assertRaises(self.common.BattleError) as error:
            self.run_pretask()

        self.assertEqual(error.exception.status, "window")
        self.assertEqual(self.attach.call_args_list, [call(101)])
        self.launch.assert_called_once_with(X_URI)
        self.record_failure.assert_not_called()

    def test_cli_treats_maintenance_and_403_as_nonfatal_startup_states(self):
        spec = importlib.util.spec_from_file_location("dotabyss_tavern_restart_job", PROJECT / "job.py")
        job = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(job)
        device_module = SimpleNamespace(DeviceError=OSError, Toolkit=self.toolkit)

        for error, label in ((self.common.ServerMaintenance(), "维护"),
                             (self.common.SessionExpired(object()), "403")):
            with self.subTest(status=error.status), redirect_stdout(StringIO()) as output:
                ui = SimpleNamespace(capture=Mock(side_effect=error), home=Mock())
                size = (1280, 720)
                with patch.dict(sys.modules, {"dotabyss_agent.device": device_module}), patch.object(
                    sys, "argv", ["job.py", "--tavern"],
                ), patch.multiple(job, _add_job_paths=Mock(), game_ui=Mock(return_value=(ui, size, size)),
                                  save_failure_frame=Mock()), patch.object(self.restart, "run") as play:
                    with self.assertRaises(SystemExit) as exit_code:
                        job.main()
                    self.assertEqual(exit_code.exception.code, 0)
                    play.assert_not_called()
                    ui.home.assert_not_called()
                    job.save_failure_frame.assert_not_called()
                self.assertIn(label, output.getvalue())

        self.resolve.assert_not_called()
        self.launch.assert_not_called()


class TestDotAbyssDmmTavernComposition(unittest.TestCase):
    def test_existing_dmm_install_prepends_startup_before_tavern(self):
        original = (PROJECT / "interface.json").read_bytes()
        with TemporaryDirectory() as folder:
            destination = Path(folder) / "interface.json"
            destination.write_bytes(original)
            self.assertTrue(dmm_project.prepare("dotabyss", destination))
            installed = destination.read_bytes()
            self.assertFalse(dmm_project.prepare("dotabyss", destination))
            self.assertEqual(destination.read_bytes(), installed)

        original_interface = json.loads(original)
        final_interface = json.loads(installed)
        launch, tavern = final_interface["pretask"]
        self.assertEqual(launch["name"], dmm_project.TASK_NAME)
        self.assertEqual(launch["args"][-2:], ["-Game", "dotabyss"])
        self.assertEqual(launch["controller"], ["Win32Front"])
        self.assertEqual(tavern, original_interface["pretask"][0])
        self.assertEqual(tavern["name"], "DotAbyssTavern")
        self.assertIn("-Tavern", tavern["args"])
        self.assertEqual(final_interface["task"], original_interface["task"])


if __name__ == "__main__":
    unittest.main()

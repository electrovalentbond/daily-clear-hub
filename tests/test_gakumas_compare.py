import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.dmm_project import TASK_NAME as DMM_TASK
from scripts.dmm_project import prepare as prepare_dmm
from scripts.gakumas_compare import PROJECTS, UPDATE_FIELDS, VERSION, pin_interface
from scripts.uu_project import TASK_NAME as UU_TASK
from scripts.uu_project import prepare as prepare_uu


class GakumasCompareTests(unittest.TestCase):
    def test_old_version_keeps_the_original_controls_and_gets_separate_identities(self):
        upstream = {
            "name": "MaaGakumasu",
            "version": VERSION,
            "github": "https://github.com/SuperWaterGod/MaaGakumasu",
            "mirrorchyan_rid": "MaaGakumasu",
            "mirrorchyanRid": "MaaGakumasu",
            "controller": [{"name": "PC", "win32": {"mouse": "SendMessageWithCursorPos"}}],
            "resource": [{"name": "DMM", "path": ["./resource/base", "./resource/DMM"]}],
            "task": [{"name": "每日挑战", "entry": "DailyChallenge"}],
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            regular = root / "regular.json"
            uu = root / "uu.json"
            regular.write_text(json.dumps(upstream), encoding="utf-8-sig")

            prepare_dmm("gakumas", regular)
            pin_interface(regular)
            prepare_uu("gakumas", regular, uu, root / "python.exe", root / "uu_project.py")
            pin_interface(uu, with_uu=True)

            for with_uu, interface in ((False, regular), (True, uu)):
                with self.subTest(with_uu=with_uu):
                    raw = interface.read_bytes()
                    project = json.loads(raw)
                    self.assertEqual((project["name"], project["label"]), PROJECTS[with_uu])
                    self.assertFalse(set(UPDATE_FIELDS) & project.keys())
                    for key in ("version", "controller", "resource", "task"):
                        self.assertEqual(project[key], upstream[key])
                    tasks = [UU_TASK, DMM_TASK] if with_uu else [DMM_TASK]
                    self.assertEqual([task["name"] for task in project["pretask"]], tasks)
                    pin_interface(interface, with_uu=with_uu)
                    self.assertEqual(interface.read_bytes(), raw)

    def test_newer_package_cannot_be_mislabeled_as_comparison(self):
        with TemporaryDirectory() as directory:
            interface = Path(directory) / "interface.json"
            raw = b'{"name": "MaaGakumasu", "version": "v1.6.0"}'
            interface.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "v1.6.0"):
                pin_interface(interface)
            self.assertEqual(interface.read_bytes(), raw)

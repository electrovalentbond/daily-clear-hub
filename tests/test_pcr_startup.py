import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from core.pcr_startup import bilibili_splash, install_startup_compatibility


class PcrStartupTest(unittest.TestCase):
    def setUp(self):
        self.splash = np.full((90, 160, 3), 252, dtype=np.uint8)
        for x in (45, 63, 81, 99):
            self.splash[37:53, x:x + 12] = (223, 195, 255)

    def test_white_splash_is_waited_out_without_tapping_or_entering_login(self):
        original = Mock()
        navigation = type("TaskPageNavigation", (), {"do": original})
        module = SimpleNamespace(TaskPageNavigation=navigation)
        data = SimpleNamespace(schema=lambda: {"abyss_schedule": {
            "table": "v1_ce1ee85de1212a3b703dee0a7e3a36d42ed97ef21e5ad915d4016378ae9d5c48",
        }})
        with patch.dict(sys.modules, {"pcrscript.tasks.task_home": module,
                                      "pcrscript": SimpleNamespace(masterdata=data),
                                      "pcrscript.masterdata": data}):
            install_startup_compatibility()
        self.assertTrue(data.SCHEMA.is_file())
        task, robot = navigation(), object()
        self.assertTrue(bilibili_splash(self.splash))
        task.do(self.splash, robot)
        original.assert_not_called()

        credential = self.splash.copy()
        credential[62:65, 57:103] = 160
        self.assertFalse(bilibili_splash(credential))
        task.do(credential, robot)
        action, screenshot, observed_robot = original.call_args.args
        self.assertIs(action, task)
        self.assertIs(screenshot, credential)
        self.assertIs(observed_robot, robot)

    def test_blank_screen_and_dark_text_near_the_logo_are_not_the_splash(self):
        with_label = self.splash.copy()
        with_label[54:57, 60:103] = 95
        self.assertFalse(bilibili_splash(with_label))
        self.assertFalse(bilibili_splash(np.full_like(self.splash, 252)))

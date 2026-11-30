import importlib
import re
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


class EventUIError(RuntimeError):
    pass


class CampaignClean:
    def __init__(self, robot, options):
        self.robot = robot
        self.ui = Mock()
        self.check_deadline = Mock()
        self.log = Mock()

    def stories(self):
        return [self.story_dialog(frame) for frame in self.robot.frames]

    def story_dialog(self, screen):
        return bool(screen.find("菜单", (840, 0, 960, 100), exact=True))


class Image:
    def __init__(self, *, detail=50, brightness=125):
        self.detail = detail
        self.brightness = brightness

    def __getitem__(self, _):
        return self

    def std(self, axis):
        return SimpleNamespace(mean=lambda: self.detail)

    def mean(self):
        return self.brightness


class Screen:
    def __init__(self, *labels, image=None, dialogue_panel=False):
        self.items = [SimpleNamespace(text=text, center=(x, y), score=.99)
                      for text, x, y in labels]
        self.image = image or Image()
        self.story_list = bool(self.find("活动剧情", (0, 0, 250, 60), exact=True))
        self.event_home = False
        self.event_quests = False
        self.dialogue_panel = dialogue_panel

    def find(self, pattern, roi=(0, 0, 960, 540), exact=False):
        match = re.fullmatch if exact else re.search
        left, top, right, bottom = roi
        return next((item for item in self.items if left <= item.center[0] <= right
                     and top <= item.center[1] <= bottom and match(pattern, item.text)), None)

    def battle_dialogue(self):
        return False


class CampaignStoryTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.enterContext(patch.dict(sys.modules, {
            "pcrscript.game_ui.event_layout": SimpleNamespace(map_dialogue=lambda frame: frame.dialogue_panel),
            "pcrscript.game_ui.screen": SimpleNamespace(EventUIError=EventUIError),
            "pcrscript.run_session": SimpleNamespace(
                clock=SimpleNamespace(monotonic=lambda: self.now, sleep=Mock()),
            ),
            "pcrscript.tasks.task_story_event": SimpleNamespace(CampaignClean=CampaignClean),
            "pcrscript.templates": SimpleNamespace(ImageTemplate=lambda *args, **kwargs: Mock(match=lambda _: None)),
        }))
        self.story = importlib.import_module("core.pcr_campaign_story")
        self.robot = SimpleNamespace(frames=[])
        self.task = self.story.AutoMasCampaignClean(self.robot)
        self.unread = Screen(("活动剧情", 150, 35), ("新内容", 560, 185))
        self.read = Screen(("活动剧情", 150, 35))
        self.movie = Screen()
        self.credits = Screen(("原作・脚本", 485, 178), ("制作スタッフ", 485, 260))

    def play(self, frames):
        self.robot.frames = frames
        return self.task.stories()

    def test_never_probes_outside_an_unread_chapter(self):
        self.assertFalse(self.task.story_dialog(self.movie))
        self.assertEqual(self.play([self.read, self.movie, self.movie, self.movie]), [False] * 4)
        self.task.ui.click.assert_not_called()

    def test_bright_blank_loading_frames_do_not_trigger_the_movie_probe(self):
        loading = Screen(image=Image(detail=0, brightness=245))
        self.assertEqual(self.play([self.unread, loading, loading, loading]), [False] * 4)
        self.task.ui.click.assert_not_called()

    def test_waits_through_credits_and_resets_when_the_chapter_list_returns(self):
        def frames():
            yield self.unread
            yield self.movie
            yield self.movie
            self.task.ui.click.assert_not_called()
            yield self.movie
            self.task.ui.click.assert_called_once_with((898, 45))
            for _ in range(15):
                self.now += 3
                yield self.credits
            yield self.read
            yield self.movie

        self.assertEqual(self.play(frames()), [False] + [True] * 18 + [False, False])
        self.task.ui.click.assert_called_once_with((898, 45))

    def test_unrelated_confirmation_is_ignored_and_movie_skip_is_confirmed_once(self):
        unrelated = Screen(("操作确认", 480, 150), ("确认", 590, 392))
        skip = Screen(("跳过这个视频吗？", 480, 150), ("取消", 370, 392), ("确定", 590, 392))
        self.play([self.unread, self.movie, self.movie, self.movie, unrelated, skip, skip, self.read])
        self.assertEqual(self.task.ui.click.call_args_list, [call((898, 45)), call(skip.items[-1])])

    def test_returns_to_dialogue_even_when_ocr_misses_the_menu_and_speaker(self):
        dialogue = Screen(("她们的故事还会继续", 440, 470), dialogue_panel=True)
        unrecognized = Screen(("界面文字", 400, 185))
        frames = [self.unread, self.movie, self.movie, self.movie, self.credits, dialogue, unrecognized]

        self.assertEqual(self.play(frames), [False, True, True, True, True, True, False])
        self.assertEqual(self.task.ui.click.call_args_list, [call((898, 45)), call((775, 495))])

    def test_movie_that_never_returns_times_out_even_on_credits(self):
        def frames():
            yield self.unread
            yield self.movie
            yield self.movie
            yield self.movie
            self.now += self.story.MOVIE_TIMEOUT + 1
            yield self.credits

        with self.assertRaisesRegex(EventUIError, "动画"):
            self.play(frames())
        self.task.ui.save.assert_called_with("story_movie_timeout", self.credits)
        self.task.ui.click.assert_called_once_with((898, 45))

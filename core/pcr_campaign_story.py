"""Compatibility for fullscreen movies and voucher exchange in story events."""

from pcrscript.game_ui.event_layout import map_dialogue
from pcrscript.game_ui.screen import EventUI, EventUIError
from pcrscript.run_session import clock as time
from pcrscript.tasks.task_story_event import CampaignClean
from pcrscript.templates import ImageTemplate

from core.pcr_campaign_exchange import (
    EXCHANGE_TITLE,
    exchange_balance_visible,
    exchange_navigation_exit,
    recover_exchange_receipt,
)


SKIP_PROMPT = r"剧情梗概|跳过(?:这个|这段|此段|当前)?(?:视频|动画|剧情)"
SKIP_CONTROL = (840, 0, 960, 100)
MOVIE_TIMEOUT = 120
EXCHANGE_NUMBER = (855, 423, 945, 465)
EXCHANGE_NUMBER_LINE = (826, 432, 936, 451)


class CampaignEventUI(EventUI):
    def observe(self, image, ocr=True):
        screen = super().observe(image, ocr=ocr)
        title = screen.find("报酬党换", EXCHANGE_TITLE, exact=True)
        if title:
            title.text = "报酬兑换"
        # RapidOCR sometimes drops the leading horizontal stroke of 一键.
        if screen.find("关卡一览", (300, 0, 700, 70), exact=True):
            button = screen.find("键扫荡", (700, 440, 920, 520), exact=True)
            if button and screen.blue_button(button):
                button.text = "一键扫荡"
        return screen

    def number(self, screen, roi):
        value = super().number(screen, roi)
        if value is None and roi == EXCHANGE_NUMBER and exchange_balance_visible(screen):
            # Keep the whole balance row to the right of its label and
            # exclude the dotted underline and the panel border.
            return super().number(screen, EXCHANGE_NUMBER_LINE)
        return value


def fullscreen_movie_candidate(screen):
    if screen.find(".+"):
        return False
    image = screen.image
    # Full-bleed animation has picture content at the edges. Reject blank
    # loading frames and leave subtitle/letterbox handling to pcr-script.
    edges = (image[:42], image[500:530], image[:, :40], image[:, -40:])
    content = image[90:450, 120:840]
    return content.std(axis=(0, 1)).mean() > 22 and all(edge.mean() > 20 for edge in edges)


def install_campaign_compatibility():
    from pcrscript.game_ui import event_layout
    from pcrscript.tasks import task_story_event

    # ActivityDaily imports its story handler lazily. Each worker runs one
    # task, so the replacement stays local to this activity daily run.
    task_story_event.CampaignClean = AutoMasCampaignClean
    original_exit = event_layout.navigation_exit

    def navigation_exit(screen):
        return exchange_navigation_exit(screen) or original_exit(screen)

    event_layout.navigation_exit = navigation_exit


class AutoMasCampaignClean(CampaignClean):
    def __init__(self, robot, options=None):
        super().__init__(robot, options)
        self.ui = CampaignEventUI(self.ui.driver, self.ui.output, self.ui.timeout)
        self._reading_stories = False
        self._skip_icon = ImageTemplate("btn_skip", threshold=.90, roi=SKIP_CONTROL)
        self._reset_movie()

    def entry_dialog(self, screen):
        if (screen.find("获得道具", (300, 0, 700, 70), exact=True)
                and screen.find("收取了以下道具。?", (250, 55, 730, 105), exact=True)
                and (close := screen.find("关闭", (350, 440, 615, 515), exact=True))):
            self.ui.click(close)
            return True
        return recover_exchange_receipt(self, screen) or super().entry_dialog(screen)

    def sweep(self, hard=True):
        if not hard:
            return super().sweep(hard=False)
        self.log("剧情困难扫荡：开始核对 H-1～H-3")
        result = super().sweep(hard=True)
        if result is False:
            reason = self.report["pending"][-1] if self.report["pending"] else "未完成"
            self.log(f"剧情困难扫荡：{reason}")
        else:
            self.log("剧情困难扫荡：已核实今日次数用完")
        return result

    def stories(self):
        self._reading_stories = True
        try:
            return super().stories()
        finally:
            self._reading_stories = False

    def _reset_movie(self, *, chapter_opened=False):
        self._chapter_opened = chapter_opened
        self._movie_started = None
        self._movie_frames = 0
        self._hotspot_tapped = False
        self._skip_tapped = False
        self._skip_confirmed = False

    def _wait_for_movie(self, screen):
        if self._movie_started is None:
            self._movie_started = time.monotonic()
        elif time.monotonic() - self._movie_started >= MOVIE_TIMEOUT:
            self.ui.save("story_movie_timeout", screen)
            raise EventUIError("活动剧情动画未结束或无法确认返回界面")
        self.check_deadline()
        time.sleep(.5)
        return True

    def story_dialog(self, screen):
        if not self._reading_stories:
            return super().story_dialog(screen)
        if screen.story_list or screen.event_home or screen.event_quests:
            self._reset_movie()
            handled = super().story_dialog(screen)
            # The upstream reader opens an unread chapter immediately after
            # this call on the story list. Do not probe unrelated blank pages.
            self._chapter_opened = not handled and screen.story_list and bool(
                screen.find("新内容|NEW|未读", (100, 55, 920, 490)))
            return handled
        if not self._chapter_opened:
            return super().story_dialog(screen)

        if screen.find(SKIP_PROMPT, (200, 60, 800, 345)):
            confirm = screen.find("跳过|确认|确定", (460, 300, 745, 500), exact=True)
            if confirm and not self._skip_confirmed:
                self.ui.save("story_movie_skip_confirm", screen)
                self.ui.click(confirm)
                self._skip_confirmed = True
            return self._wait_for_movie(screen)
        if screen.find("菜单", SKIP_CONTROL, exact=True) or screen.battle_dialogue():
            self._reset_movie(chapter_opened=True)
            return super().story_dialog(screen)
        if map_dialogue(screen):
            # The dialogue panel can return before its menu or speaker OCR
            # is readable. Reuse the event dialogue's known advance point.
            self._reset_movie(chapter_opened=True)
            self.ui.click((775, 495))
            return True

        fullscreen = fullscreen_movie_candidate(screen)
        skip = screen.find("跳过", SKIP_CONTROL, exact=True)
        if not skip and fullscreen:
            skip = self._skip_icon.match(screen.image)
        if skip:
            if not (self._skip_tapped or self._skip_confirmed):
                self.ui.click(skip)
                self._skip_tapped = True
            return self._wait_for_movie(screen)
        if fullscreen:
            self._movie_frames += 1
            if self._movie_frames == 3 and not (self._hotspot_tapped or self._skip_tapped or self._skip_confirmed):
                self.ui.save("story_fullscreen_movie", screen)
                self.ui.click((898, 45))
                self._hotspot_tapped = True
                self.log("检测到活动全屏动画，尝试打开跳过并等待剧情返回")
            if self._movie_started is None and self._movie_frames < 3:
                time.sleep(.5)
                return True
        else:
            self._movie_frames = 0
        if self._movie_frames >= 3 or self._movie_started is not None:
            # Song titles and credits can have readable text for much of
            # the movie. Wait until recognisable game UI actually returns.
            reward = screen.find("报酬确认|获得报酬|获得奖励|剧情解锁|解锁了|新剧情", (250, 0, 710, 240))
            if reward and super().story_dialog(screen):
                self._reset_movie(chapter_opened=True)
                return True
            return self._wait_for_movie(screen)
        return super().story_dialog(screen)

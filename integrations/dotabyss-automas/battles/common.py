"""Screenshot-based controls for the Japanese DMM client."""

from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep

import cv2
import numpy as np


IMAGES = Path(__file__).with_name("images")
HOME_NAV = (84, 615, 94, 94)
QUEST_NAV = (762, 615, 102, 94)
ADVENTURES_TITLE = (90, 7, 145, 60)
BACK_BUTTON = (0, 0, 100, 79)
PAUSE_BUTTON = (1170, 645, 96, 62)
RESULT_TITLE = (0, 0, 365, 90)
RESULT_NEXT = (1115, 600, 164, 98)
CLAIM_NEXT = (525, 420, 225, 299)
GAME_START = (470, 609, 349, 102)
INTRO_SKIP = (1134, 0, 146, 65)
SOUND_NOTICE = (430, 397, 413, 64)
SOUND_OK = (631, 450, 238, 65)
LOGIN_REWARD_TITLE = (500, 165, 280, 91)


class BattleError(RuntimeError):
    def __init__(self, message, *, status="failed"):
        super().__init__(message)
        self.status = status


@lru_cache(maxsize=None)
def template(name):
    # imdecode accepts paths containing non-ASCII characters on Windows.
    pixels = np.fromfile(IMAGES / f"{name}.png", dtype=np.uint8)
    return cv2.imdecode(pixels, cv2.IMREAD_COLOR)


class BattleUI:
    def __init__(self, device):
        self.device = device

    def capture(self):
        return self.device.screenshot()

    def find(self, name, frame=None, *, region=None, threshold=0.90):
        image = self.capture() if frame is None else frame
        x, y, width, height = region or (0, 0, image.shape[1], image.shape[0])
        image = image[y:y + height, x:x + width]
        anchor = template(name)
        height, width = anchor.shape[:2]
        if image.shape[0] < height or image.shape[1] < width:
            return None
        scores = cv2.matchTemplate(image, anchor, cv2.TM_CCOEFF_NORMED)
        _, score, _, (left, top) = cv2.minMaxLoc(scores)
        if score >= threshold:
            return x + left, y + top, width, height
        return None

    def wait(self, names, *, timeout=12, region=None, threshold=0.90):
        names = (names,) if isinstance(names, str) else names
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            frame = self.capture()
            if not self.close_overlays(frame):
                for name in names:
                    box = self.find(name, frame, region=region, threshold=threshold)
                    if box:
                        return name, box
            sleep(0.25)
        raise BattleError(f"等待游戏界面超时（{' / '.join(names)}）")

    def click(self, x, y):
        self.device.click(x, y)
        sleep(0.35)

    def click_box(self, box):
        x, y, width, height = box
        self.click(x + width // 2, y + height // 2)

    def navigate(self, find_button, arrived, *, description, timeout=15):
        """Retry a navigation tap only while its source and button can be verified."""
        deadline = monotonic() + timeout
        next_click_at = monotonic()
        clicks = 0
        while monotonic() < deadline:
            frame = self.capture()
            if self.close_overlays(frame):
                continue
            if arrived(frame):
                return frame
            if clicks < 3 and monotonic() >= next_click_at:
                button = find_button(frame)
                if button:
                    self.click_box(button)
                    clicks += 1
                    next_click_at = monotonic() + 2
            sleep(0.25)
        raise BattleError(f"未能打开{description}（入口点击 {clicks} 次）", status="wrong_scene")

    def swipe(self, x1, y1, x2, y2, duration=450):
        self.device.swipe(x1, y1, x2, y2, duration)
        sleep(0.45)

    def close_overlays(self, frame):
        if self.find("common_disassembly", frame, region=(520, 15, 245, 65)):
            cancel = self.find("common_disassembly_cancel", frame, region=(400, 610, 280, 90))
            if cancel:
                self.click_box(cancel)
            raise BattleError("已遇到装备自动分解确认，请处理装备后再执行", status="blocked")

        if self.find("common_exit_title", frame, region=(530, 181, 231, 66)):
            close = self.find("common_exit_cancel", frame, region=(414, 430, 245, 105))
            if not close:
                raise BattleError("退出游戏确认弹窗未关闭", status="blocked")
        elif self.find("common_web_copy", frame, region=(325, 285, 630, 90)):
            close = self.find("common_web_close", frame, region=(400, 420, 270, 115))
        else:
            close = self.find("common_login_close", frame, region=(535, 620, 210, 91))
            close = close or self.find("common_offer_close", frame, region=(1170, 0, 110, 100))
        if close:
            self.click_box(close)
            return True
        return False

    def _navigation_visible(self, frame):
        return (
            self.find("common_home_tab", frame, region=HOME_NAV)
            or self.find("common_home_active", frame, region=HOME_NAV)
            or self.find("common_back", frame, region=BACK_BUTTON)
        )

    def _startup_prompt(self, frame):
        if self.find("common_sound_notice", frame, region=SOUND_NOTICE):
            ok = self.find("common_sound_ok", frame, region=SOUND_OK)
            if ok:
                return "sound", ok
        if self.find("common_login_reward_title", frame, region=LOGIN_REWARD_TITLE, threshold=0.86):
            next_box = self.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85)
            return ("login_reward", next_box) if next_box else None
        start = self.find("common_game_start", frame, region=GAME_START, threshold=0.80)
        if start:
            return "title", start
        skip = self.find("common_login_bonus_skip", frame, region=INTRO_SKIP)
        if skip:
            return "login_bonus", skip
        skip = self.find("common_intro_skip", frame, region=INTRO_SKIP, threshold=0.80)
        if skip:
            return "intro", skip
        return None

    def resume_startup(self, frame):
        # Let legacy reward tasks handle any game scene already open.
        if self._startup_prompt(frame):
            self.home()

    def home_visible(self, frame):
        box = self.find("common_home_active", frame, region=HOME_NAV)
        if not box:
            return False
        x, y, w, h = box
        # Template correlation can still match a tab dimmed by a modal.
        return np.quantile(frame[y:y + h, x:x + w].min(axis=2), 0.90) >= 200

    def home(self):
        deadline = monotonic() + 40
        last_prompt = None
        retry_at = 0
        home_seen_at = None
        while monotonic() < deadline:
            frame = self.capture()
            if self.close_overlays(frame):
                home_seen_at = None
                continue
            prompt = self._startup_prompt(frame)
            if prompt:
                home_seen_at = None
                name, box = prompt
                now = monotonic()
                if last_prompt is None:
                    deadline = now + 60
                if name != last_prompt or now >= retry_at:
                    self.click_box(box)
                    last_prompt = name
                    retry_at = monotonic() + 1.5
                sleep(0.25)
                continue
            if self.home_visible(frame):
                now = monotonic()
                if home_seen_at is None:
                    home_seen_at = now
                elif now - home_seen_at >= 0.75:
                    return
                sleep(0.25)
                continue
            home_seen_at = None
            target = self.find("common_home_tab", frame, region=HOME_NAV)
            target = target or self.find("common_back", frame, region=BACK_BUTTON)
            if target:
                self.click_box(target)
                sleep(0.45)
                continue
            sleep(0.25)
        if last_prompt in {"login_reward", "login_bonus"}:
            raise BattleError("登录奖励界面未进入主城，请检查游戏画面", status="wrong_scene")
        raise BattleError("无法回到游戏主页，请检查当前游戏画面", status="wrong_scene")

    def adventures(self):
        def arrived(frame):
            return self.find("common_adventures", frame, region=ADVENTURES_TITLE)

        if arrived(self.capture()):
            return
        self.home()

        def find_quest_tab(frame):
            if self.home_visible(frame):
                return self.find("common_quest_tab", frame, region=QUEST_NAV)
            return None

        self.navigate(find_quest_tab, arrived, description="任务选择页")

    def battle(self, *, return_to=None):
        """Enable battle controls and dismiss verified settlement screens."""
        deadline = monotonic() + 240
        entry_deadline = monotonic() + 30
        controls_seen = False
        cleared = False
        defeated = False
        clicks = {"auto": 0, "speed": 0}
        while monotonic() < deadline:
            frame = self.capture()
            if self.find("common_failed", frame, region=RESULT_TITLE, threshold=0.86):
                if not defeated:
                    deadline = min(deadline, monotonic() + 12)
                defeated = True
                next_box = self.find("common_next", frame, region=RESULT_NEXT)
                if next_box:
                    try:
                        self.click_box(next_box)
                    except (OSError, RuntimeError) as exc:
                        raise BattleError("战斗失败，结算页无法返回", status="defeat") from exc
                    raise BattleError("战斗失败，已结束本项日常", status="defeat")
            elif self.close_overlays(frame):
                continue
            elif self.find("common_clear", frame, region=RESULT_TITLE, threshold=0.86):
                next_box = self.find("common_next", frame, region=RESULT_NEXT)
                if next_box:
                    self.click_box(next_box)
                    cleared = True
            elif self.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85):
                self.click(2, 2)
                cleared = True
            elif cleared and (self._navigation_visible(frame) or (return_to and self.find(return_to, frame))):
                return
            elif self.find("common_pause", frame, region=PAUSE_BUTTON):
                controls_seen = True
                # The white AUTO button and white single arrow are the two off states.
                for name, x in (("auto", 898), ("speed", 1034)):
                    target = self.find(f"common_{name}_off", frame, region=(x, 653, 150, 51))
                    if target:
                        if clicks[name] >= 2:
                            raise BattleError(f"未能开启战斗{'AUTO' if name == 'auto' else '倍速'}")
                        self.click_box(target)
                        clicks[name] += 1
                        break
            elif not (controls_seen or cleared or defeated) and monotonic() > entry_deadline:
                raise BattleError("未识别到战斗界面或结算画面")
            sleep(0.35)

        if defeated:
            raise BattleError("战斗失败，结算页未返回", status="defeat")
        raise BattleError("等待战斗结算超时")

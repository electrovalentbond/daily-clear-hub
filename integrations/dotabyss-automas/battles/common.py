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
CONFIRM_TITLE = (500, 60, 280, 332)
CONFIRM_CANCEL = (417, 373, 238, 211)
QUEST_DETAIL_TITLE = (520, 12, 250, 62)
QUEST_DETAIL_CLOSE = (1176, 13, 75, 65)
SCENE_STABLE_SECONDS = 0.45
NAVIGATION_RETRY_SECONDS = 2.0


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
        self.submitted = False

    def capture(self):
        park_cursor = getattr(self.device, "park_cursor", None)
        if park_cursor is not None and park_cursor() is True:
            sleep(0.2)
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

    def find_bright(self, name, frame, *, region, threshold=0.90, light=185):
        box = self.find(name, frame, region=region, threshold=threshold)
        if box:
            x, y, width, height = box
            if np.quantile(frame[y:y + height, x:x + width].min(axis=2), 0.90) >= light:
                return box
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

    def submit(self, box):
        """Record a possible game-state change before sending its input."""
        self.submitted = True
        self.click_box(box)

    def navigate(self, find_button, arrived, *, description, timeout=15, offsets=((0, 0),)):
        """Wait for a stable control or destination, retrying only on the verified source."""
        deadline = monotonic() + timeout
        next_click_at = 0
        clicks = 0
        arrival_since = button_since = None
        previous_button = None
        while monotonic() < deadline:
            frame = self.capture()
            if self.close_overlays(frame):
                arrival_since = button_since = previous_button = None
                continue
            now = monotonic()
            if arrived(frame):
                button_since = previous_button = None
                if arrival_since is None:
                    arrival_since = now
                elif now - arrival_since >= SCENE_STABLE_SECONDS:
                    return frame
            else:
                arrival_since = None
                button = find_button(frame)
                if button != previous_button:
                    previous_button = button
                    button_since = now
                elif button and now >= next_click_at and now - button_since >= SCENE_STABLE_SECONDS:
                    x, y, width, height = button
                    dx, dy = offsets[clicks % len(offsets)]
                    self.click_box((x + dx, y + dy, width, height))
                    clicks += 1
                    next_click_at = monotonic() + NAVIGATION_RETRY_SECONDS
            sleep(0.25)
        raise BattleError(f"未能打开{description}（入口点击 {clicks} 次）", status="wrong_scene")

    def swipe(self, x1, y1, x2, y2, duration=450):
        self.device.swipe(x1, y1, x2, y2, duration)
        sleep(0.45)

    def _overlay_button(self, frame):
        if self.find_bright("common_exit_title", frame, region=(530, 181, 231, 66)):
            close = self.find_bright("common_exit_cancel", frame, region=(414, 430, 245, 105))
            if not close:
                raise BattleError("退出游戏确认弹窗未关闭", status="blocked")
            return close
        if self.find("common_web_copy", frame, region=(325, 285, 630, 90)):
            return self.find_bright("common_web_close", frame, region=(400, 420, 270, 115))
        return (self.find_bright("common_login_close", frame, region=(535, 620, 210, 91))
                or self.find("common_offer_close", frame, region=(1170, 0, 110, 100)))

    def _disassembly_cancel(self, frame):
        return self.find_bright("common_disassembly_cancel", frame, region=(400, 610, 280, 90))

    def close_overlays(self, frame):
        if self.find_bright("common_disassembly", frame, region=(520, 15, 245, 65)):
            if cancel := self._disassembly_cancel(frame):
                self.click_box(cancel)
            raise BattleError("已遇到装备自动分解确认，请处理装备后再执行", status="blocked")
        close = self._overlay_button(frame)
        if close:
            self.click_box(close)
            return True
        return False

    def _navigation_visible(self, frame):
        return (
            self.find_bright("common_home_tab", frame, region=HOME_NAV)
            or self.find_bright("common_home_active", frame, region=HOME_NAV)
            or self.find_bright("common_back", frame, region=BACK_BUTTON)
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

    def home_visible(self, frame):
        # Mission pages can retain the highlighted home tab below their own back button.
        return bool(self.find_bright("common_home_active", frame, region=HOME_NAV, light=200)
                    and not self.find_bright("common_back", frame, region=BACK_BUTTON))

    def _recovery_button(self, frame):
        if self.find_bright("common_disassembly", frame, region=(520, 15, 245, 65)):
            return self._disassembly_cancel(frame)
        if close := self._overlay_button(frame):
            return close
        if (self.find_bright("common_failed", frame, region=RESULT_TITLE, threshold=.86)
                or self.find_bright("common_clear", frame, region=RESULT_TITLE, threshold=.86)):
            return self.find_bright("common_next", frame, region=RESULT_NEXT)
        if self.find_bright("common_claim_next", frame, region=CLAIM_NEXT, threshold=.85):
            return (0, 0, 4, 4)  # The settlement UI advances on a tap in the top-left corner.
        if self.find_bright("claims_receipt_title", frame, region=(473, 30, 329, 153), threshold=.86):
            return self.find("claims_ok", frame, region=(544, 500, 195, 198))
        if self.find_bright("interception_skip_message", frame, region=(493, 245, 297, 53)):
            return self.find_bright("interception_skip_cancel", frame, region=(429, 450, 200, 85))
        if self.find_bright("common_confirm", frame, region=CONFIRM_TITLE, threshold=.87):
            return self.find_bright("common_exit_cancel", frame, region=CONFIRM_CANCEL, threshold=.87)
        if self.find_bright("free_pack_dialog_title", frame, region=(530, 21, 220, 52)):
            return self.find_bright("free_pack_dialog_cancel", frame, region=(425, 610, 225, 68), threshold=.87)
        if (self.find_bright("faction_sweep_popup", frame, region=(315, 99, 660, 50))
                or self.find_bright("event_skip_stamina", frame, region=(370, 73, 540, 56))):
            return self.find("faction_sweep_close", frame, region=(978, 10, 60, 60))
        if self.find_bright("exploration_detail", frame, region=QUEST_DETAIL_TITLE, threshold=.87):
            return self.find("exploration_detail_close", frame, region=QUEST_DETAIL_CLOSE)
        if self.find_bright("claims_gift_title", frame, region=(484, 12, 310, 65)):
            return self.find_bright("claims_close", frame, region=(438, 594, 193, 107), threshold=.87)
        return (self.find_bright("common_home_tab", frame, region=HOME_NAV)
                or self.find_bright("common_back", frame, region=BACK_BUTTON))

    def home(self):
        deadline = monotonic() + 40
        last_prompt = None
        next_click_at = 0
        previous_target = None
        target_since = None
        home_seen_at = None
        while monotonic() < deadline:
            frame = self.capture()
            now = monotonic()
            prompt = self._startup_prompt(frame)
            if prompt:
                if last_prompt is None:
                    deadline = now + 60
                last_prompt, box = prompt
                target = (last_prompt, box)
            else:
                box = self._recovery_button(frame)
                target = ("return", box) if box else None
            if not target and self.home_visible(frame):
                if home_seen_at is None:
                    home_seen_at = now
                elif now - home_seen_at >= 0.75:
                    return
            else:
                home_seen_at = None
            if target != previous_target:
                previous_target = target
                target_since = now
                next_click_at = now
            elif target and now >= next_click_at and now - target_since >= SCENE_STABLE_SECONDS:
                self.click_box(target[1])
                next_click_at = monotonic() + NAVIGATION_RETRY_SECONDS
            sleep(0.25)
        if last_prompt in {"login_reward", "login_bonus"}:
            raise BattleError("登录奖励界面未进入主城，请检查游戏画面", status="wrong_scene")
        raise BattleError("无法回到游戏主页，请检查当前游戏画面", status="wrong_scene")

    def adventures(self):
        def arrived(frame):
            return self.find_bright("common_adventures", frame, region=ADVENTURES_TITLE)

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
        retry_at = {}

        def try_click(name, box):
            if box and monotonic() >= retry_at.get(name, 0):
                self.click_box(box)
                retry_at[name] = monotonic() + NAVIGATION_RETRY_SECONDS
                return True
            return False

        while monotonic() < deadline:
            frame = self.capture()
            if self.find("common_failed", frame, region=RESULT_TITLE, threshold=0.86):
                if not defeated:
                    deadline = min(deadline, monotonic() + 12)
                defeated = True
                next_box = self.find("common_next", frame, region=RESULT_NEXT)
                try:
                    try_click("result", next_box)
                except (OSError, RuntimeError) as exc:
                    raise BattleError("战斗失败，结算页无法返回", status="defeat") from exc
            elif defeated:
                raise BattleError("战斗失败，已结束本项日常", status="defeat")
            elif self.close_overlays(frame):
                continue
            elif self.find("common_clear", frame, region=RESULT_TITLE, threshold=0.86):
                next_box = self.find("common_next", frame, region=RESULT_NEXT)
                if try_click("result", next_box):
                    cleared = True
            elif self.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85):
                if try_click("reward", (0, 0, 4, 4)):
                    cleared = True
            elif cleared and (self._navigation_visible(frame) or (return_to and self.find(return_to, frame))):
                return
            elif self.find("common_pause", frame, region=PAUSE_BUTTON):
                controls_seen = True
                # The white AUTO button and white single arrow are the two off states.
                for name, x in (("auto", 898), ("speed", 1034)):
                    target = self.find(f"common_{name}_off", frame, region=(x, 653, 150, 51))
                    if target:
                        if clicks[name] >= 5 and monotonic() >= retry_at[name]:
                            raise BattleError(f"未能开启战斗{'AUTO' if name == 'auto' else '倍速'}")
                        if try_click(name, target):
                            clicks[name] += 1
                            break
            elif not (controls_seen or cleared or defeated) and monotonic() > entry_deadline:
                raise BattleError("未识别到战斗界面或结算画面")
            sleep(0.35)

        if defeated:
            raise BattleError("战斗失败，结算页未返回", status="defeat")
        raise BattleError("等待战斗结算超时")

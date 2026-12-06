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
REWARD_TAP = (0, 0, 4, 4)
GAME_START = (470, 609, 349, 102)
INTRO_SKIP = (1134, 0, 146, 65)
SOUND_NOTICE = (430, 397, 413, 64)
SOUND_OK = (631, 450, 238, 65)
LOGIN_REWARD_TITLE = (500, 165, 280, 91)
WEB_NOTICE = (325, 285, 630, 90)
WEB_CLOSE_BUTTON = (400, 420, 270, 115)
WEB_CLOSE_LABEL = (430, 445, 211, 70)
WEB_CLOSE_ICON = (888, 187, 64, 56)
CONFIRM_TITLE = (500, 60, 280, 332)
CONFIRM_CANCEL = (417, 373, 238, 211)
QUEST_DETAIL_TITLE = (520, 12, 250, 62)
QUEST_DETAIL_CLOSE = (1176, 13, 75, 65)
SESSION_TITLE = (489, 14, 302, 66)
SESSION_BODY = (380, 314, 527, 78)
SCENE_STABLE_SECONDS = 0.70
CLICK_INTERVAL_SECONDS = 0.85
CLICK_RETRY_SECONDS = 2.0
SUBMIT_RETRY_SECONDS = 5.0


class BattleError(RuntimeError):
    def __init__(self, message, *, status="failed"):
        super().__init__(message)
        self.status = status


class SessionExpired(BattleError):
    def __init__(self, frame):
        super().__init__("游戏显示错误代码 403，本轮操作已中断", status="session_expired")
        self.frame = frame


@lru_cache(maxsize=None)
def template(name):
    # imdecode accepts paths containing non-ASCII characters on Windows.
    pixels = np.fromfile(IMAGES / f"{name}.png", dtype=np.uint8)
    return cv2.imdecode(pixels, cv2.IMREAD_COLOR)


class ClickRetry:
    """Reconfirm the same live control before sending or repeating an input."""

    def __init__(self, ui, *, submit=False, offsets=((0, 0),)):
        self.ui = ui
        self.submit = submit
        self.offsets = offsets
        self.clicks = 0
        self._button = None
        self._seen_at = 0
        self._retry_at = 0
        self._interrupted = False

    def step(self, button):
        now = monotonic()
        if button != self._button:
            if self.submit and self.clicks:
                self._interrupted = True
            self._button = button
            self._seen_at = now
            return False
        if (not button or self._interrupted or (self.submit and self.clicks >= 2)
                or now < self._retry_at or now - self._seen_at < SCENE_STABLE_SECONDS):
            return False
        x, y, w, h = button
        dx, dy = self.offsets[self.clicks % len(self.offsets)]
        if not self.ui._click(x + w // 2 + dx, y + h // 2 + dy, submit=self.submit):
            return False
        self.clicks += 1
        self._retry_at = monotonic() + (SUBMIT_RETRY_SECONDS if self.submit else CLICK_RETRY_SECONDS)
        return True


class BattleUI:
    def __init__(self, device):
        self.device = device
        self.submitted = False
        self.report = lambda _message: None
        self._next_input_at = 0
        self._overlay_click = ClickRetry(self)

    def capture(self):
        park_cursor = getattr(self.device, "park_cursor", None)
        if park_cursor is not None and park_cursor() is True:
            sleep(0.2)
        frame = self.device.screenshot()
        if isinstance(frame, np.ndarray) and frame.shape == (720, 1280, 3) and self._session_expired(frame):
            raise SessionExpired(frame)
        return frame

    def _session_expired(self, frame):
        if not self.find_bright("common_session_title", frame, region=SESSION_TITLE):
            return False
        body = self.find_bright("common_session_body", frame, region=SESSION_BODY)
        if not body:
            return False
        x, y, _, height = body
        # A whole-line match can tolerate a different final digit. Verify 403 on its own.
        code = self.find_bright("common_session_403", frame, region=(x + 391, y, 65, height), threshold=.97)
        if not code:
            return False
        x, y, width, height = code
        following = frame[y:y + height, x + width:x + width + 22]
        return np.count_nonzero(following.min(axis=2) >= 200) < 8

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

    def _click(self, x, y, *, submit):
        if monotonic() < self._next_input_at:
            return False
        if submit:
            self.submitted = True
        self.device.click(x, y)
        self._next_input_at = monotonic() + CLICK_INTERVAL_SECONDS
        return True

    def navigate(self, find_button, arrived, *, description, timeout=15,
                 offsets=((0, 0),), submit=False):
        """Wait for a stable control or destination, retrying only on the verified source."""
        deadline = monotonic() + timeout
        click = ClickRetry(self, submit=submit, offsets=offsets)
        arrival_since = None
        while monotonic() < deadline:
            frame = self.capture()
            now = monotonic()
            if self.close_overlays(frame):
                click.step(None)
                arrival_since = None
            elif arrived(frame):
                click.step(None)
                if arrival_since is None:
                    arrival_since = now
                elif now - arrival_since >= SCENE_STABLE_SECONDS:
                    return frame
            else:
                arrival_since = None
                click.step(find_button(frame))
            sleep(0.25)
        raise BattleError(f"未能确认{description}（点击 {click.clicks} 次）",
                          status="blocked" if submit and click.clicks else "wrong_scene")

    def swipe(self, x1, y1, x2, y2, duration=450):
        delay = self._next_input_at - monotonic()
        if delay > 0:
            sleep(delay)
        self.device.swipe(x1, y1, x2, y2, duration)
        self._next_input_at = monotonic() + CLICK_INTERVAL_SECONDS

    def _overlay_button(self, frame):
        if self.find_bright("common_exit_title", frame, region=(530, 181, 231, 66)):
            close = self.find_bright("common_exit_cancel", frame, region=(414, 430, 245, 105))
            if not close:
                raise BattleError("退出游戏确认弹窗未关闭", status="blocked")
            return close
        if self.find_bright("common_web_copy", frame, region=WEB_NOTICE):
            # A client variant has the same notice and a narrower Close button.
            return (self.find_bright("common_web_close", frame, region=WEB_CLOSE_BUTTON)
                    or self.find_bright("claims_close", frame, region=WEB_CLOSE_LABEL)
                    or self.find("exploration_detail_close", frame, region=WEB_CLOSE_ICON))
        return (self.find_bright("common_login_close", frame, region=(535, 620, 210, 91))
                or self.find("common_offer_close", frame, region=(1170, 0, 110, 100)))

    def _disassembly_cancel(self, frame):
        return self.find_bright("common_disassembly_cancel", frame, region=(400, 610, 280, 90))

    def close_overlays(self, frame):
        if self.find_bright("common_disassembly", frame, region=(520, 15, 245, 65)):
            # Recovery owns this confirmation and can retry its verified Cancel.
            raise BattleError("已遇到装备自动分解确认，请处理装备后再执行", status="blocked")
        close = self._overlay_button(frame)
        self._overlay_click.step(close)
        if close:
            sleep(0.25)
        return close is not None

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
        if self.find_bright("common_claim_next", frame, region=CLAIM_NEXT, threshold=.85):
            return REWARD_TAP  # The settlement UI advances on a tap in the top-left corner.
        if (self.find("common_failed", frame, region=RESULT_TITLE, threshold=.86)
                or self.find("common_clear", frame, region=RESULT_TITLE, threshold=.86)):
            return self.find_bright("common_next", frame, region=RESULT_NEXT)
        if self.find_bright("claims_receipt_title", frame, region=(473, 30, 329, 240), threshold=.86):
            ok = self.find("claims_ok", frame, region=(544, 440, 195, 258))
            if ok:
                x, y, width, height = ok
                blue, green, red = np.median(frame[y:y + height, x:x + width], axis=(0, 1))
                if red >= 225 and green >= 153 and blue < 88:
                    return ok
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
        if self.find_bright("event_mission_title", frame, region=(507, 23, 266, 44)):
            return self.find("exploration_detail_close", frame, region=(1100, 24, 66, 46))
        return (self.find_bright("common_home_tab", frame, region=HOME_NAV)
                or self.find_bright("common_back", frame, region=BACK_BUTTON))

    def home(self):
        deadline = monotonic() + 40
        last_prompt = None
        click = ClickRetry(self)
        home_seen_at = None
        while monotonic() < deadline:
            frame = self.capture()
            now = monotonic()
            prompt = self._startup_prompt(frame)
            if prompt:
                if last_prompt is None:
                    deadline = now + 60
                last_prompt, box = prompt
            else:
                box = self._recovery_button(frame)
            if not box and self.home_visible(frame):
                if home_seen_at is None:
                    home_seen_at = now
                elif now - home_seen_at >= 0.75:
                    return
            else:
                home_seen_at = None
            click.step(box)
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

    def _battle_visible(self, frame):
        return (self.find("common_pause", frame, region=PAUSE_BUTTON)
                or self.find("common_clear", frame, region=RESULT_TITLE, threshold=.86)
                or self.find("common_failed", frame, region=RESULT_TITLE, threshold=.86)
                or self.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=.85))

    def battle(self, *, return_to=None, start=None):
        """Enable battle controls and dismiss verified settlement screens."""
        if start is not None:
            self.navigate(start, self._battle_visible, description="战斗入场", timeout=30, submit=True)
        deadline = monotonic() + 240
        entry_deadline = monotonic() + 30
        controls_seen = False
        cleared = False
        defeated = False
        settlement = ClickRetry(self)
        controls = {name: ClickRetry(self) for name in ("auto", "speed")}
        returned_since = None

        while monotonic() < deadline:
            frame = self.capture()
            box = None
            failed = self.find("common_failed", frame, region=RESULT_TITLE, threshold=0.86)
            if failed and not defeated:
                deadline = min(deadline, monotonic() + 12)
                defeated = True
            if self.close_overlays(frame):
                settlement.step(None)
                returned_since = None
                continue
            if self.find_bright("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85):
                box = REWARD_TAP
                cleared = not defeated
            elif failed:
                box = self.find_bright("common_next", frame, region=RESULT_NEXT)
            elif defeated:
                raise BattleError("战斗失败，已结束本项日常", status="defeat")
            elif self.find("common_clear", frame, region=RESULT_TITLE, threshold=0.86):
                box = self.find_bright("common_next", frame, region=RESULT_NEXT)
                cleared = True
            elif cleared and (self._navigation_visible(frame) or (return_to and self.find(return_to, frame))):
                now = monotonic()
                if returned_since is None:
                    returned_since = now
                elif now - returned_since >= SCENE_STABLE_SECONDS:
                    return
                settlement.step(None)
                sleep(0.25)
                continue
            elif self.find("common_pause", frame, region=PAUSE_BUTTON):
                controls_seen = True
                # The white AUTO button and white single arrow are the two off states.
                for name, x in (("auto", 898), ("speed", 1034)):
                    target = self.find(f"common_{name}_off", frame, region=(x, 653, 150, 51))
                    controls[name].step(target)
            elif not (controls_seen or cleared or defeated) and monotonic() > entry_deadline:
                raise BattleError("未识别到战斗界面或结算画面")
            returned_since = None
            try:
                settlement.step(box)
            except (OSError, RuntimeError) as exc:
                if defeated:
                    raise BattleError("战斗失败，结算页无法返回", status="defeat") from exc
                raise
            sleep(0.35)

        if defeated:
            raise BattleError("战斗失败，结算页未返回", status="defeat")
        raise BattleError("等待战斗结算超时")

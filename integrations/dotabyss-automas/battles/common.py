"""Screenshot-based controls for the Japanese DMM client."""

from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep

import cv2
import numpy as np

from .client_update import server_maintenance_visible
from .exploration_popups import event_detail_close


IMAGES = Path(__file__).with_name("images")
SCENE_WIDTH = 1280
SCENE_HEIGHT = 720
SCENE_WIDTH_TOLERANCE = 5
NETWORK_RETRY_INTERVAL = 3
NETWORK_RETRY_LIMIT = 5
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
RENEWAL_CLOSE = (978, 10, 70, 65)
CONFIRM_TITLE = (500, 60, 280, 332)
# Ticket expiry notices place Cancel below the item details (y=562..614).
# Search the full left button column, excluding the adjacent Use button.
CONFIRM_CANCEL = (417, 373, 228, 315)
QUEST_DETAIL_TITLE = (520, 12, 250, 62)
QUEST_DETAIL_CLOSE = (1176, 13, 75, 65)
SESSION_TITLE = (489, 14, 302, 66)
SESSION_BODY = (380, 314, 527, 78)
DISASSEMBLY_TITLE = (520, 15, 245, 65)
DISASSEMBLY_SETTINGS = (300, 121, 630, 63)
DISASSEMBLY_CONFIRM = (630, 604, 233, 97)
DISASSEMBLY_CANCEL = (400, 610, 280, 90)
DISASSEMBLY_REWARD_TITLE = (534, 14, 218, 256)
DISASSEMBLY_CONFIRM_TIMEOUT = 12
DISASSEMBLY_REWARD_WINDOW = 18
SCENE_STABLE_SECONDS = 0.70
CLICK_INTERVAL_SECONDS = 0.85
CLICK_RETRY_SECONDS = 2.0
SUBMIT_RETRY_SECONDS = 5.0
WAIT_FOR_POPUP = object()


class BattleError(RuntimeError):
    def __init__(self, message, *, status="failed"):
        super().__init__(message)
        self.status = status


class SessionExpired(BattleError):
    def __init__(self, frame):
        super().__init__("游戏显示错误代码 403，本轮操作已中断", status="session_expired")
        self.frame = frame


class ServerMaintenance(BattleError):
    def __init__(self):
        super().__init__("游戏更新维护中", status="maintenance")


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
        self._recovery_count = ui.recovery_count

    def step(self, button):
        now = self.ui.task_time()
        if self._recovery_count != self.ui.recovery_count:
            # Recheck controls after a resize or network retry without replaying a submission.
            self._recovery_count = self.ui.recovery_count
            self._button = None
            if self.submit and self.clicks:
                self._interrupted = True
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
        self._retry_at = self.ui.task_time() + (SUBMIT_RETRY_SECONDS if self.submit else CLICK_RETRY_SECONDS)
        return True


class BattleUI:
    def __init__(self, device, *, battle_task=False):
        self.device = device
        self.battle_task = battle_task
        self.submitted = False
        self.report = lambda _message: None
        self.task_popup_button = None
        self._native_width = SCENE_WIDTH
        self._next_input_at = 0
        self.restore_window = None
        self.recovery_count = 0
        self._recovery_wait = 0.0
        self._overlay_click = ClickRetry(self)
        self._disassembly_click = ClickRetry(self, submit=True)
        self._disassembly_clear_since = None
        self._disassembly_submitted_at = None
        self._disassembly_receipt_dismissed = False

    def _screenshot(self):
        park_cursor = getattr(self.device, "park_cursor", None)
        if park_cursor is not None and park_cursor() is True:
            sleep(0.2)
        return self.device.screenshot()

    def _restore_viewport(self, width, height):
        started = monotonic()
        self.report(f"检测到游戏客户区为 {width}×{height}，正在恢复至 {SCENE_WIDTH}×{SCENE_HEIGHT}")
        self.restore_window()
        # Win32 may already report the target size while FramePool still
        # supplies frames captured before the resize. Never act on those.
        deadline = monotonic() + 2
        while True:
            frame = self._screenshot()
            if isinstance(frame, np.ndarray) and frame.shape[:2] == (SCENE_HEIGHT, SCENE_WIDTH):
                self._recovery_wait += monotonic() - started
                self.recovery_count += 1
                self.report("游戏客户区已恢复至 1280×720，继续当前任务")
                return frame
            if monotonic() >= deadline:
                raise BattleError("调整窗口后未获取到 1280×720 游戏画面", status="resolution")
            sleep(.1)

    def _capture_frame(self, *, recover_window=True):
        frame = self._screenshot()
        if not isinstance(frame, np.ndarray):
            return frame, frame, None
        height, width = frame.shape[:2]
        if height != SCENE_HEIGHT or abs(width - SCENE_WIDTH) > SCENE_WIDTH_TOLERANCE:
            if not recover_window or self.restore_window is None:
                raise BattleError(f"实际客户区截图为 {width}×{height}", status="resolution")
            frame = self._restore_viewport(width, height)
            width = SCENE_WIDTH
        self._native_width = width
        scene = frame if width == SCENE_WIDTH else cv2.resize(frame, (SCENE_WIDTH, SCENE_HEIGHT))
        # A centred dialog can retain its original font width after the window
        # returns to 1280. Retry still requires both 通信 and the gold button.
        system = self.find_bright("common_session_title", scene, region=SESSION_TITLE, threshold=.83)
        if system and self._session_expired(scene):
            raise SessionExpired(frame)
        if server_maintenance_visible(self, scene):
            raise ServerMaintenance()
        return frame, scene, self._network_button(scene) if system else None

    def _network_button(self, scene):
        # 通信 is shared by the timeout and connection-error messages.
        if self.find_bright("common_network_communication", scene, region=(320, 260, 580, 160)):
            button = self.find("common_network_retry", scene, region=(500, 590, 280, 100))
        elif (self.find_bright("common_session_body", scene, region=SESSION_BODY)
              and self.find_bright("common_connection_200", scene, region=(828, 330, 65, 40), threshold=.97)):
            # Reconnecting at the title screen shows OK instead of Retry.
            button = self.find("common_sound_ok", scene, region=(530, 610, 220, 82))
        else:
            return None
        return self._active_gold_button(scene, button)

    @staticmethod
    def _active_gold_button(scene, button):
        if button:
            x, y, w, h = button
            blue, green, red = cv2.split(scene[y:y + h, x:x + w])
            if ((red > 225) & (green > 153) & (blue < 88)).mean() >= .60:
                return button
        return None

    def task_time(self):
        """Exclude window and network recovery from the interrupted step."""
        return monotonic() - self._recovery_wait

    def capture(self, *, raw=False, recover=True):
        frame, scene, retry = self._capture_frame(recover_window=recover)
        if retry and recover:
            started = self.task_time()
            attempts = 0
            next_retry = monotonic()
            while retry:
                now = monotonic()
                if now >= next_retry:
                    if attempts >= NETWORK_RETRY_LIMIT:
                        raise BattleError("网络连接连续重试后仍未恢复", status="blocked")
                    x, y, w, h = retry
                    if self._click(x + w // 2, y + h // 2, submit=False):
                        attempts += 1
                        self.recovery_count += 1
                        next_retry = monotonic() + NETWORK_RETRY_INTERVAL
                        self.report(f"网络连接异常，已点击重试（第 {attempts} 次）")
                sleep(.25)
                frame, scene, retry = self._capture_frame()
            self._recovery_wait += self.task_time() - started
            self.report("网络弹窗已关闭，继续当前任务")
        return frame if raw else scene

    def _native_x(self, x):
        # Invert the resize's pixel-center mapping before issuing native Win32 input.
        return min(self._native_width - 1, max(0, int((x + 0.5) * self._native_width / SCENE_WIDTH)))

    def _session_expired(self, frame):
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
        deadline = self.task_time() + timeout
        while self.task_time() < deadline:
            frame = self.capture()
            if self.close_overlays(frame):
                deadline = self._disassembly_deadline(deadline)
            else:
                for name in names:
                    box = self.find(name, frame, region=region, threshold=threshold)
                    if box:
                        return name, box
            sleep(0.25)
        raise BattleError(f"等待游戏界面超时（{' / '.join(names)}）")

    def read_scene(self):
        """Read the game scene after any recognized foreground popup is handled."""
        deadline = self.task_time() + DISASSEMBLY_REWARD_WINDOW + 3
        while self.task_time() < deadline:
            frame = self.capture()
            if not self.close_overlays(frame):
                return frame
        raise BattleError("处理弹窗后未能确认游戏画面", status="wrong_scene")

    def _click(self, x, y, *, submit):
        if monotonic() < self._next_input_at:
            return False
        if submit:
            self.submitted = True
        self.device.click(self._native_x(x), y)
        self._next_input_at = monotonic() + CLICK_INTERVAL_SECONDS
        return True

    def navigate(self, find_button, arrived, *, description, timeout=15,
                 offsets=((0, 0),), submit=False, dismiss_popups=True):
        """Wait for a stable control or destination, retrying only on the verified source."""
        deadline = self.task_time() + timeout
        click = ClickRetry(self, submit=submit, offsets=offsets)
        arrival_since = None
        while self.task_time() < deadline:
            frame = self.capture()
            now = self.task_time()
            covered = self.close_overlays(frame) if dismiss_popups else self._close_disassembly(frame)
            if covered:
                deadline = self._disassembly_deadline(deadline)
                click.step(None)
                arrival_since = None
            elif arrived(frame):
                click.step(None)
                if arrival_since is None:
                    arrival_since = now
                elif now - arrival_since >= SCENE_STABLE_SECONDS:
                    if click.clicks:
                        self._disassembly_progress()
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
        self.device.swipe(self._native_x(x1), y1, self._native_x(x2), y2, duration)
        self._next_input_at = monotonic() + CLICK_INTERVAL_SECONDS

    @staticmethod
    def _bright_close_icon(frame, close):
        x, y, w, h = close
        icon = frame[y:y + h, x:x + w]
        return np.mean(cv2.inRange(icon, (185, 185, 0), (255, 255, 140)) > 0) >= .20

    def _renewal_close(self, frame):
        # The monthly renewal reminder shares its X with the sweep dialog.
        # Verify both coloured headings and an undimmed X, never the offers.
        close = self.find("faction_sweep_close", frame, region=RENEWAL_CLOSE, threshold=.93)
        if not close:
            return None
        x, y, _, _ = close
        dx, dy = x - 995, y - 28
        for top, colour in ((28, (110, 50, 60)), (252, (111, 46, 91))):
            band = frame[top + dy:top + dy + 36, 270 + dx:985 + dx]
            if np.mean(cv2.inRange(band, tuple(c - 15 for c in colour),
                                   tuple(c + 15 for c in colour)) > 0) < .7:
                return None
            if np.mean(band[:, 200:540].min(axis=2) > 185) < .05:
                return None
        if self._bright_close_icon(frame, close):
            return close
        return WAIT_FOR_POPUP

    def _overlay_button(self, frame):
        # The tavern campaign greeting dims both headers. Advance only on
        # the pale speech panel, away from the start and replay buttons.
        if (np.mean(cv2.inRange(frame[365:452, 590:1040], (235, 225, 200), (255, 255, 235)) > 0) > .72
                and np.mean(cv2.inRange(frame[333:361, 582:756], (130, 35, 75), (165, 65, 110)) > 0) > .55
                and self.find("tavern_scene_title", frame, region=(101, 14, 74, 48))
                and self.find("tavern_scene_operations", frame, region=(1095, 171, 131, 46))):
            return (911, 421, 85, 24)
        # After reconnecting, acknowledge only the observed centred codes.
        # Leave the interrupted action to verify its own settlement.
        if (self.find_bright("common_error_title", frame, region=(581, 21, 118, 50))
                and any(self.find_bright(name, frame, region=(695, 350, 56, 43), threshold=.97)
                        for name in ("common_error_16", "common_error_30"))):
            button = self.find("common_sound_ok", frame, region=(530, 610, 220, 82))
            return self._active_gold_button(frame, button)
        # A special interception victory can leave a narrow level-up notice.
        if (self.find_bright("common_confirm", frame, region=(593, 194, 94, 47))
                and self.find("interception_title", frame, region=(100, 13, 149, 44))):
            close = self.find("faction_sweep_close", frame, region=(890, 190, 55, 54))
            if close and self._bright_close_icon(frame, close):
                return close
        # Task handlers can recognize a modal whose next control is still becoming visible.
        if self.task_popup_button and (target := self.task_popup_button(frame)):
            return target
        if close := self._renewal_close(frame):
            return close
        if close := event_detail_close(self, frame):
            return close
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

    def disassembly_visible(self, frame):
        return self.find_bright("common_disassembly", frame, region=DISASSEMBLY_TITLE)

    def disassembly_confirm(self, frame):
        if not (self.disassembly_visible(frame)
                and self.find("idle_dismantle_settings", frame, region=DISASSEMBLY_SETTINGS)):
            return None
        button = self.find("idle_dismantle_confirm", frame, region=DISASSEMBLY_CONFIRM)
        if button:
            x, y, width, height = button
            blue, green, red = np.median(frame[y:y + height, x:x + width], axis=(0, 1))
            if blue < 88 and green >= 153 and red >= 225:
                return button
        return None

    def disassembly_result(self, frame):
        if self.disassembly_visible(frame):
            return None
        header = self.find_bright("idle_dismantle_header_text", frame, region=DISASSEMBLY_REWARD_TITLE)
        if not header:
            return None
        _, y, _, height = header
        close = self.find("idle_dialog_close", frame, region=(830, max(0, y - 10), 425, height + 20))
        if close:
            x, y, width, height = close
            blue, green, red = cv2.split(frame[y:y + height, x:x + width])
            if np.mean((blue >= 180) & (green >= 180) & (red < 115)) >= .20:
                return close
        return None

    def _disassembly_cancel(self, frame):
        return self.find_bright("common_disassembly_cancel", frame, region=DISASSEMBLY_CANCEL)

    def _recent_disassembly_result(self, frame):
        started = self._disassembly_submitted_at
        if started is not None and self.task_time() - started < DISASSEMBLY_REWARD_WINDOW:
            return self.disassembly_result(frame)
        return None

    def _disassembly_deadline(self, deadline):
        if self._disassembly_click.clicks:
            return max(deadline, self._disassembly_submitted_at + DISASSEMBLY_REWARD_WINDOW + 2)
        return deadline

    def _disassembly_progress(self):
        # A verified new phase can stand in for a separate disassembly receipt.
        self._disassembly_submitted_at = None

    def _close_disassembly(self, frame):
        if self.disassembly_visible(frame):
            self._disassembly_clear_since = None
            if self._disassembly_submitted_at is not None:
                if self.task_time() - self._disassembly_submitted_at >= DISASSEMBLY_CONFIRM_TIMEOUT:
                    raise BattleError("已确认装备自动分解，未能核实结算", status="blocked")
                return True
            confirm = self.disassembly_confirm(frame)
            if confirm:
                self._overlay_click.step(None)
                if self._disassembly_click.step(confirm):
                    self._disassembly_submitted_at = self.task_time()
                    self.report("已按游戏现有自动分解设置确认装备分解")
                return True
            self._disassembly_click.step(None)
            cancel = self._disassembly_cancel(frame)
            if not cancel or self._overlay_click.step(cancel):
                raise BattleError("无法核对按现有设置自动分解装备的确认，请检查游戏画面", status="blocked")
            return True
        if close := self._recent_disassembly_result(frame):
            self._disassembly_clear_since = None
            if self._overlay_click.step(close):
                self._disassembly_receipt_dismissed = True
            return True
        if self._disassembly_click.clicks:
            self._overlay_click.step(None)
            now = self.task_time()
            if self._disassembly_clear_since is None:
                self._disassembly_clear_since = now
            if now - self._disassembly_clear_since < SCENE_STABLE_SECONDS:
                return True
            self._disassembly_click = ClickRetry(self, submit=True)
            if self._disassembly_receipt_dismissed:
                self._disassembly_progress()
                self._disassembly_receipt_dismissed = False
        self._disassembly_click.step(None)
        return False

    def close_overlays(self, frame):
        if self._close_disassembly(frame):
            sleep(0.25)
            return True
        close = self._overlay_button(frame)
        self._overlay_click.step(None if close is WAIT_FOR_POPUP else close)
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
            ok = (self.find("common_sound_ok", frame, region=SOUND_OK)
                  or self.find("claims_ok", frame, region=SOUND_OK))
            if ok:
                x, y, width, height = ok
                blue, green, red = np.median(frame[y:y + height, x:x + width], axis=(0, 1))
                if blue < 88 and green >= 153 and red >= 225:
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
        if self.disassembly_visible(frame):
            return self._disassembly_cancel(frame)
        if close := self._recent_disassembly_result(frame):
            return close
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
        if title := self.find_bright("common_confirm", frame, region=CONFIRM_TITLE, threshold=.87):
            if cancel := self.find_bright("common_exit_cancel", frame, region=CONFIRM_CANCEL, threshold=.87):
                return cancel
            # Once tickets expire the conversion receipt has only an X on
            # the same title bar. Ignore dimmed controls behind another modal.
            close = self.find("faction_sweep_close", frame, region=(980, title[1] - 10, 70, 52), threshold=.93)
            return close if close and self._bright_close_icon(frame, close) else None
        if self.find_bright("free_pack_dialog_title", frame, region=(530, 21, 220, 52)):
            return self.find_bright("free_pack_dialog_cancel", frame, region=(425, 610, 225, 68), threshold=.87)
        if (self.find_bright("faction_sweep_popup", frame, region=(315, 99, 660, 50))
                or self.find_bright("event_skip_stamina", frame, region=(370, 73, 540, 56))):
            return self.find("faction_sweep_close", frame, region=(978, 10, 60, 60))
        if self.find_bright("exploration_detail", frame, region=QUEST_DETAIL_TITLE, threshold=.87):
            return self.find("exploration_detail_close", frame, region=QUEST_DETAIL_CLOSE)
        if self.find_bright("main_map", frame, region=(58, 40, 300, 72)):
            return self.find_bright("main_close", frame, region=(1170, 40, 95, 86))
        if self.find_bright("claims_gift_title", frame, region=(484, 12, 310, 65)):
            return self.find_bright("claims_close", frame, region=(438, 594, 193, 107), threshold=.87)
        if self.find_bright("event_mission_title", frame, region=(507, 23, 266, 44)):
            return self.find("exploration_detail_close", frame, region=(1100, 24, 66, 46))
        return (self.find_bright("common_home_tab", frame, region=HOME_NAV)
                or self.find_bright("common_back", frame, region=BACK_BUTTON))

    def home(self):
        deadline = self.task_time() + 40
        last_prompt = None
        click = ClickRetry(self)
        home_seen_at = None
        while self.task_time() < deadline:
            frame = self.capture()
            now = self.task_time()
            if self.battle_task and self._close_disassembly(frame):
                deadline = self._disassembly_deadline(deadline)
                home_seen_at = None
                click.step(None)
                sleep(0.25)
                continue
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
            click.step(None if box is WAIT_FOR_POPUP else box)
            sleep(0.25)
        if last_prompt in {"login_reward", "login_bonus"}:
            raise BattleError("登录奖励界面未进入主城，请检查游戏画面", status="wrong_scene")
        raise BattleError("无法回到游戏主页，请检查当前游戏画面", status="wrong_scene")

    def adventures(self):
        def arrived(frame):
            return self.find_bright("common_adventures", frame, region=ADVENTURES_TITLE)

        if arrived(self.read_scene()):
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
        deadline = self.task_time() + 240
        entry_deadline = self.task_time() + 30
        controls_seen = False
        cleared = False
        defeated = False
        settlement = ClickRetry(self)
        controls = {name: ClickRetry(self) for name in ("auto", "speed")}
        returned_since = None

        while self.task_time() < deadline:
            frame = self.capture()
            try:
                covered = self.close_overlays(frame)
            except (SessionExpired, ServerMaintenance):
                raise
            except (OSError, RuntimeError) as exc:
                if defeated:
                    raise BattleError(f"战斗失败，{exc}", status="defeat") from exc
                raise
            if covered:
                deadline = self._disassembly_deadline(deadline)
                entry_deadline = self._disassembly_deadline(entry_deadline)
                settlement.step(None)
                for control in controls.values():
                    control.step(None)
                returned_since = None
                continue
            box = None
            failed = self.find("common_failed", frame, region=RESULT_TITLE, threshold=0.86)
            if failed and not defeated:
                deadline = min(deadline, self.task_time() + 12)
                defeated = True
                self._disassembly_progress()
            if self.find_bright("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85):
                box = REWARD_TAP
                if not (cleared or defeated):
                    self._disassembly_progress()
                cleared = not defeated
            elif failed:
                box = self.find_bright("common_next", frame, region=RESULT_NEXT)
            elif defeated:
                raise BattleError("战斗失败，已结束本项日常", status="defeat")
            elif self.find("common_clear", frame, region=RESULT_TITLE, threshold=0.86):
                box = self.find_bright("common_next", frame, region=RESULT_NEXT)
                if not cleared:
                    self._disassembly_progress()
                cleared = True
            elif cleared and (self._navigation_visible(frame) or (return_to and self.find(return_to, frame))):
                now = self.task_time()
                if returned_since is None:
                    returned_since = now
                elif now - returned_since >= SCENE_STABLE_SECONDS:
                    self._disassembly_progress()
                    return
                settlement.step(None)
                sleep(0.25)
                continue
            elif self.find("common_pause", frame, region=PAUSE_BUTTON):
                if not controls_seen:
                    self._disassembly_progress()
                controls_seen = True
                # The white AUTO button and white single arrow are the two off states.
                for name, x in (("auto", 898), ("speed", 1034)):
                    target = self.find(f"common_{name}_off", frame, region=(x, 653, 150, 51))
                    controls[name].step(target)
            elif not (controls_seen or cleared or defeated) and self.task_time() > entry_deadline:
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

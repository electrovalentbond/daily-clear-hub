"""Collect the town's accumulated exploration rewards."""

from time import monotonic, sleep

from .common import CLAIM_NEXT, BattleError


CHEST = (1065, 600, 177, 108)
REWARD_TITLE = (495, 35, 290, 91)
REWARD_SUMMARY = (61, 536, 182, 65)
DISMANTLE_TITLE = (520, 15, 245, 65)
DISMANTLE_CLOSE = (830, 10, 425, 296)


def _chest(ui, frame):
    filled = ui.find("idle_chest_filled", frame, region=CHEST)
    if filled:
        return "filled", filled
    closed = ui.find("idle_chest_closed", frame, region=CHEST)
    return ("closed", closed) if closed else (None, None)


def _dismantle_confirm(ui, frame):
    # 仅确认按游戏现有自动分解设置列出的装备，不修改分解设置。
    if ui.find("idle_dismantle_settings", frame, region=(300, 121, 630, 63)):
        return ui.find("idle_dismantle_confirm", frame, region=(630, 604, 233, 97))
    return None


def _dismantle_result(ui, frame):
    header = ui.find("idle_dismantle_header_text", frame, region=(534, 14, 218, 256))
    if header is None:
        return None
    _, y, _, height = header
    return ui.find("idle_dialog_close", frame, region=(830, max(0, y - 10), 425, height + 20))


def _idle_receipt(ui, frame, *, acknowledged):
    if not ui.find("idle_reward_title", frame, region=REWARD_TITLE):
        return False
    # 首张收据同时核对挂机专用的经验汇总栏，随后才接受继续翻页。
    return acknowledged or bool(ui.find("idle_reward_summary", frame, region=REWARD_SUMMARY))


def _collect_reward(ui, initial):
    started = monotonic()
    ready_at = started
    home_since = None
    claimed = False
    dismantled = False
    dismissed_dismantle = False
    reward_pages = 0

    while monotonic() < started + 35:
        frame = ui.capture()
        now = monotonic()
        if ui.find("common_disassembly", frame, region=DISMANTLE_TITLE):
            home_since = None
            if not dismantled:
                confirm = _dismantle_confirm(ui, frame)
                if confirm is None:
                    ui.close_overlays(frame)
                    raise BattleError("无法核对挂机领奖的自动分解确认", status="blocked")
                ui.click_box(confirm)
                dismantled = True
                ready_at = monotonic() + 1
        elif ui.close_overlays(frame):
            home_since = None
        elif dismantled and not dismissed_dismantle and (close := _dismantle_result(ui, frame)):
            home_since = None
            ui.click_box(close)
            dismissed_dismantle = True
        elif _idle_receipt(ui, frame, acknowledged=claimed):
            home_since = None
            next_box = ui.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85)
            if next_box and now >= ready_at:
                if reward_pages >= 4:
                    raise BattleError("挂机奖励结算未能返回主城")
                # 「確認して次へ」是翻页提示，按游戏约定点击左上角空白处。
                ui.click(2, 2)
                reward_pages += 1
                claimed = True
                ready_at = monotonic() + 1
        elif ui.home_visible(frame) and not ui.find("idle_dialog_close", frame, region=DISMANTLE_CLOSE):
            chest, _ = _chest(ui, frame)
            home_since = now if home_since is None else home_since
            if chest and now - home_since >= 1:
                if claimed or (initial == "filled" and chest == "closed"):
                    return "done"
                if initial == chest == "closed" and now - started >= 6 and not dismantled:
                    return "skipped"
        else:
            home_since = None
        sleep(0.25)

    if dismantled:
        raise BattleError("自动分解后未能核对挂机奖励结算")
    raise BattleError("未能确认挂机宝箱的领奖结果")


def run(ui):  # 领取当前已经累积的挂机奖励。
    ui.home()  # 宝箱点击限于已确认的主城。
    initial, chest = _chest(ui, ui.capture())  # 定位右下角的已积累或关闭宝箱。
    if chest is None:  # 未识别到宝箱时停止，避免点击其他入口。
        raise BattleError("主城未识别到挂机宝箱", status="wrong_scene")  # 提示实际停留状态。
    ui.click_box(chest)  # 只点击一次宝箱，等待可验证的结算。
    return _collect_reward(ui, initial)  # 等待领取完成或确认当前无需领取。

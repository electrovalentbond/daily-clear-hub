"""Collect the town's accumulated exploration rewards."""

from time import sleep

from .common import CLAIM_NEXT, REWARD_TAP, BattleError, ClickRetry


CHEST = (1065, 600, 177, 108)
OPEN_CHEST_GEMS = (1130, 611, 59, 39)
OPEN_CHEST_BODY = (1150, 644, 51, 43)
OPEN_CHEST_BUTTON = (1110, 621, 74, 48)
REWARD_TITLE = (495, 35, 290, 91)
REWARD_SUMMARY = (61, 536, 182, 65)
DISMANTLE_CLOSE = (830, 10, 425, 296)


def _chest(ui, frame):
    filled = ui.find("idle_chest_filled", frame, region=CHEST)
    if filled:
        return "filled", filled
    # 中等积累时只在宝箱上方显示宝石，以宝石和箱身确认入口，避开闪光和倒计时。
    if (ui.find("idle_chest_open_gems", frame, region=OPEN_CHEST_GEMS)
            and ui.find("idle_chest_open_body", frame, region=OPEN_CHEST_BODY)):
        return "filled", OPEN_CHEST_BUTTON
    closed = ui.find("idle_chest_closed", frame, region=CHEST)
    return ("closed", closed) if closed else (None, None)


def _idle_receipt(ui, frame, *, acknowledged):
    if not ui.find("idle_reward_title", frame, region=REWARD_TITLE):
        return False
    # 首张收据同时核对挂机专用的经验汇总栏，随后才接受继续翻页。
    return acknowledged or bool(ui.find("idle_reward_summary", frame, region=REWARD_SUMMARY))


def _collect_reward(ui, initial=None, source_box=None):
    started = ui.task_time()
    home_since = None
    claimed = False
    open_chest = ClickRetry(ui, submit=True)
    dismantle = ClickRetry(ui, submit=True)
    dismiss = ClickRetry(ui)

    while ui.task_time() < started + 35:
        frame = ui.capture()
        now = ui.task_time()
        chest_target = dismantle_target = dismiss_target = None
        if ui.disassembly_visible(frame):
            home_since = None
            if not dismantle.clicks:
                dismantle_target = ui.disassembly_confirm(frame)
                if dismantle_target is None:
                    raise BattleError("无法核对挂机领奖的自动分解确认", status="blocked")
        elif dismantle.clicks and (close := ui.disassembly_result(frame)):
            home_since = None
            dismiss_target = close
        elif ui.close_overlays(frame):
            home_since = None
        elif _idle_receipt(ui, frame, acknowledged=claimed):
            home_since = None
            if ui.find("common_claim_next", frame, region=CLAIM_NEXT, threshold=0.85):
                dismiss_target = REWARD_TAP
        elif ui.home_visible(frame) and not ui.find("idle_dialog_close", frame, region=DISMANTLE_CLOSE):
            chest, box = _chest(ui, frame)
            home_since = now if home_since is None else home_since
            if chest and now - home_since >= 1:
                # The game can settle directly to a closed chest after auto-dismantling,
                # including when the chest was displayed closed before the first click.
                chest_settled = (chest == "closed" and open_chest.clicks
                                 and (initial == "filled" or dismantle.clicks))
                if claimed or chest_settled:
                    return "done"
                if initial == chest == "closed" and now - started >= 8 and not dismantle.clicks:
                    return "skipped"
            if not claimed and not dismantle.clicks and chest == initial and box == source_box:
                chest_target = box
        else:
            home_since = None
        open_chest.step(chest_target)
        dismantle.step(dismantle_target)
        if dismiss.step(dismiss_target) and dismiss_target == REWARD_TAP:
            claimed = True
        sleep(0.25)

    if dismantle.clicks:
        raise BattleError("自动分解后未能核对挂机奖励结算")
    raise BattleError("未能确认挂机宝箱的领奖结果")


def run(ui):  # 领取当前已经累积的挂机奖励。
    if _idle_receipt(ui, ui.capture(), acknowledged=False):  # 中断后可直接处理上一轮结算。
        return _collect_reward(ui)
    ui.home()  # 宝箱点击限于已确认的主城。
    deadline = ui.task_time() + 5
    while ui.task_time() < deadline:
        frame = ui.capture()
        if ui.home_visible(frame):
            initial, chest = _chest(ui, frame)
            if chest:
                return _collect_reward(ui, initial, chest)
        sleep(.25)  # 主城右下角的物品提示可能短暂挡住宝箱。
    raise BattleError("主城未识别到挂机宝箱", status="wrong_scene")

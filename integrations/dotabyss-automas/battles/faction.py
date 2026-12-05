"""Complete the available faction quests using their free challenge counts."""

from time import monotonic, sleep

from .common import ADVENTURES_TITLE, QUEST_DETAIL_TITLE, BattleError
from .numbers import read_number


# 势力书签的插图按星期变化，标题和列表内五张卡片的排列固定。
ENTRY = (875, 354, 185, 58)
TITLE = (96, 12, 180, 48)
CARD_CENTERS = (142, 391, 640, 889, 1139)
DETAIL_BUTTONS = (540, 614, 415, 74)
SWEEP_PROMPT = (315, 99, 660, 50)
DETAIL_BUFF = (928, 280, 130, 42)
ATTEMPT_LIMITS = (("faction_attempt_limit", 3), ("faction_attempt_limit_four", 4))


def _open_list(ui):
    # 书签标题在插图下方，使用标题定位书签后点卡片内的插图。
    def button(frame):
        if not ui.find("common_adventures", frame, region=ADVENTURES_TITLE):
            return None
        return (ui.find("faction_entry", frame, region=ENTRY)
                or ui.find("faction_campaign_entry", frame, region=ENTRY))

    ui.navigate(button, lambda frame: ui.find("faction_title", frame, region=TITLE),
                description="势力任务列表", offsets=((0, -44), (0, -20), (0, -75)))


def _remaining_attempts(ui, frame, attempts):
    x, y, width, _ = attempts
    counter = (x + width + 5, y - 5, 53, 30)
    # 促销活动会把每日免费上限从 3 次提高到 4 次。
    for name, maximum in ATTEMPT_LIMITS:
        if limit := ui.find(name, frame, region=counter):
            slash_x, slash_y, _, height = limit
            remaining = read_number(frame, (slash_x - 15, slash_y - 1, 15, height + 2),
                                    cutoff=0.68, min_height=10, max_difference=0.26)
            if remaining is not None and 0 <= remaining <= maximum:
                return remaining
    return None


def _card(ui, frame, center):
    if ui.find("faction_inactive", frame, region=(center - 112, 428, 224, 51)):
        return 0, None

    attempts = ui.find("faction_attempt_label", frame, region=(center - 96, 608, 192, 42))
    if attempts is None:
        return None
    remaining = _remaining_attempts(ui, frame, attempts)
    if remaining == 0:
        return 0, None
    if remaining is None:
        return None
    challenge = ui.find("faction_challenge", frame, region=(center - 48, 574, 96, 50))
    return (remaining, challenge) if challenge is not None else None


def _cards(ui, *, changed=None):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        frame = ui.capture()
        if ui.close_overlays(frame):
            continue
        if changed is not None and _close_detail(ui, frame):
            continue
        if ui.find("faction_title", frame, region=TITLE):
            cards = [_card(ui, frame, center) for center in CARD_CENTERS]
            if all(card is not None for card in cards):
                if changed is None:
                    return cards
                index, previous = changed
                if cards[index][0] < previous:
                    return cards
        sleep(0.25)
    if changed is not None:
        raise BattleError("势力任务结算后无法确认挑战次数已减少")
    raise BattleError("无法读取势力任务的剩余挑战次数")


def _close_detail(ui, frame):
    # 周回奖励关闭后，详情弹窗可能保留在势力列表之上。
    if ui.find("faction_sweep_popup", frame, region=SWEEP_PROMPT):
        close = ui.find("faction_sweep_close", frame, region=(978, 16, 60, 55))
    elif ui.find("faction_detail_buff", frame, region=DETAIL_BUFF):
        close = ui.find("faction_detail_close", frame, region=(1180, 22, 63, 47))
    else:
        return False
    if close is None:
        return False
    ui.click_box(close)
    return True


def _sweep(ui, remaining):
    ui.wait(("faction_sweep_popup",), region=SWEEP_PROMPT)
    if remaining > 1:
        ui.click_box(ui.wait(("faction_max",), region=(848, 229, 97, 82))[1])
    ui.submit(ui.wait(("faction_sweep_confirm",), region=(645, 611, 203, 80))[1])
    reward = ui.wait(("faction_sweep_reward",), timeout=30, region=(540, 488, 203, 70))[1]
    ui.click_box(reward)


def _challenge(ui, index, remaining):
    def button(frame):
        if ui.find("faction_title", frame, region=TITLE):
            card = _card(ui, frame, CARD_CENTERS[index])
            if card is not None and card[0] == remaining:
                return card[1]
        return None

    def opened(frame):
        return (ui.find("faction_sweep_popup", frame, region=SWEEP_PROMPT)
                or ui.find("faction_detail_buff", frame, region=DETAIL_BUFF))

    def detail_button(frame, name):
        if ui.find_bright("exploration_detail", frame, region=QUEST_DETAIL_TITLE):
            return ui.find(name, frame, region=DETAIL_BUTTONS)
        return None

    frame = ui.navigate(button, opened, description="势力任务详情")
    if ui.find("faction_sweep_popup", frame, region=SWEEP_PROMPT):
        _sweep(ui, remaining)
        return

    first_clear = ui.find("faction_first_clear", frame, region=(903, 87, 184, 46))
    sweep = ui.find("faction_sweep_option", frame, region=DETAIL_BUTTONS)
    if not first_clear and sweep:
        ui.navigate(lambda current: detail_button(current, "faction_sweep_option"),
                    lambda current: ui.find("faction_sweep_popup", current, region=SWEEP_PROMPT),
                    description="势力任务周回确认")
        _sweep(ui, remaining)
        return

    ui.navigate(lambda current: detail_button(current, "faction_sortie"),
                lambda current: ui.find("faction_sortie_count", current, region=(365, 354, 145, 55)),
                description="势力任务出击确认")
    ui.submit(ui.wait(("faction_sortie_confirm",), region=(645, 444, 202, 74))[1])
    ui.battle(return_to="faction_detail_buff")


def run(ui):  # 刷取今日开放的势力任务。
    ui.adventures()  # 进入任务选择页。
    _open_list(ui)  # 核对常规或活动中的势力书签并进入列表后再读取次数。
    cards = _cards(ui)  # 读取五张势力卡片的剩余次数。
    limit = sum(remaining for remaining, _ in cards)  # 以初始免费次数作为执行上限。
    for _ in range(limit):  # 每轮只在上轮次数确实减少后继续。
        available = next(((i, n) for i, (n, _) in enumerate(cards) if n), None)  # 找到可打的势力。
        if available is None:  # 已耗尽今日开放关卡的免费次数。
            return "done"  # 本轮已经消耗过免费次数。
        index, remaining = available  # 保存当前势力及其剩余次数。
        _challenge(ui, index, remaining)  # 首通用战斗，已可周回时用免费次数扫荡。
        cards = _cards(ui, changed=(index, remaining))  # 核对结算结果，未扣次数就结束并报错。
    return "done" if limit else "skipped"  # 没有免费次数时正常跳过。

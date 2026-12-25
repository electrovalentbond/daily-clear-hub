"""Very Hard 9-2 sweeps, interrupted by free bonus quests."""

from . import event
from .common import BattleError, REWARD_TAP

COST = 40
MAP_STAMINA = (1031, 66, 112, 28)
DETAIL_BALANCES = ((974, 565, 92, 37), (1136, 565, 80, 37))


def _list(ui, frame):
    return ui.find_bright("main_list", frame, region=(95, 12, 330, 50))


def _map(ui, frame):
    return ui.find_bright("main_map", frame, region=(58, 40, 300, 72))


def _pending(ui, frame):
    if _map(ui, frame) or _list(ui, frame):
        # The badge pulses and shifts vertically. Use the bright foreground
        # page as the visibility guard and keep a stable crystal click target.
        if ui.find("main_bonus_active", frame, region=(5, 544, 205, 85), threshold=.78):
            return (55, 520, 100, 60)


def _popup(ui, frame):
    return ui.find_bright("main_bonus_popup", frame, region=(400, 155, 480, 75))


def _boss(ui, frame):
    return ui.find_bright("main_bonus_title", frame, region=(485, 19, 305, 55))


def _detail(ui, frame):
    return (event._detail_visible(ui, frame)
            and ui.find_bright("main_detail", frame, region=(220, 110, 265, 53)))


def _balances(ui, frame, cost):
    if _detail(ui, frame) and ui.find("event_detail_stamina", frame, region=event.DETAIL_COST):
        for cutoff in (.70, .60, .75):
            pair = event._balances(frame, DETAIL_BALANCES, cutoff=cutoff)
            if pair and pair[0] - pair[1] == cost:
                return pair


def _open_map(ui):
    def ready(frame):
        return _boss(ui, frame) or _popup(ui, frame) or _map(ui, frame) or _pending(ui, frame)

    def enter(frame):
        if event._quest_visible(ui, frame):
            return ui.find_bright("main_entry", frame, region=(530, 185, 325, 88))

    frame = ui.navigate(enter, lambda f: ready(f) or _list(ui, f), description="主线章节")
    if ready(frame):
        return frame

    def selected(f):
        if _list(ui, f):
            return ui.find_bright("main_very_hard", f, region=(20, 325, 172, 100))

    def difficulty(f):
        if _list(ui, f):
            return (40, 350, 125, 50)

    def chapter(f):
        if selected(f):
            return ui.find_bright("main_nine", f, region=(208, 68, 366, 490))

    def challenge(f):
        if row := chapter(f):
            return ui.find_bright("main_challenge", f, region=(1070, row[1] - 27, 116, 82))

    frame = ui.navigate(difficulty, lambda f: ready(f) or selected(f), description="主线 Very Hard")
    for _ in range(5):
        if ready(frame) or challenge(frame):
            break
        ui.swipe(735, 520, 735, 125)
        frame = ui.navigate(lambda _: None, lambda f: ready(f) or selected(f), description="主线章节列表")
    return ui.navigate(challenge, ready, description="Very Hard 第九章")


def _sweep_boss(ui):
    def enter(frame):
        if _popup(ui, frame):
            return event._yellow_button(ui, "main_bonus_go", frame, (625, 480, 240, 95))
        return _pending(ui, frame)

    def skip(frame):
        if _boss(ui, frame):
            return ui.find_bright("event_detail_skip", frame, region=event.DETAIL_BUTTONS)

    def free_skip(frame):
        return ui.find_bright("main_bonus_confirm", frame, region=(465, 180, 350, 75))

    def confirm(frame):
        if free_skip(frame):
            return event._yellow_button(ui, "event_skip_confirm", frame, (625, 495, 240, 90))

    ui.navigate(enter, lambda f: _boss(ui, f), description="额外 Boss 详情")
    ui.navigate(skip, free_skip, description="额外 Boss 免费扫荡确认")
    ui.navigate(confirm, lambda f: event._reward_visible(ui, f),
                description="额外 Boss 扫荡结算", timeout=30, submit=True)


def _settle(ui):
    def advance(frame):
        if event._reward_visible(ui, frame):
            return REWARD_TAP
        if _detail(ui, frame):
            return ui.find("event_detail_close", frame, region=event.DETAIL_CLOSE)

    def arrived(frame):
        return (_popup(ui, frame) or _boss(ui, frame) or _map(ui, frame)
                or _list(ui, frame) or event._quest_visible(ui, frame))

    ui.navigate(advance, arrived, description="主线结算或额外 Boss", timeout=25)


def _stamina(frame):
    for cutoff in (None, .60, .70):
        amount = event._stamina_amount(frame, MAP_STAMINA, fraction=True, cutoff=cutoff)
        if amount is not None:
            return amount


def run(ui):
    frame = ui.read_scene()
    if not (_map(ui, frame) or _list(ui, frame) or _boss(ui, frame) or _popup(ui, frame)):
        ui.adventures()
    previous = None
    for _ in range(60):
        frame = _open_map(ui)
        if _popup(ui, frame) or _boss(ui, frame) or _pending(ui, frame):
            ui.report("优先扫荡额外 Boss")
            _sweep_boss(ui)
            _settle(ui)
            continue

        stamina = _stamina(frame)
        if stamina is None:
            raise BattleError("无法读取主线当前体力")
        if previous is not None and stamina >= previous:
            raise BattleError("主线扫荡后体力未减少，停止重复提交")
        ui.report(f"主线 Very Hard 9-2 当前体力 {stamina}")
        if stamina < COST:
            frame = ui.navigate(
                lambda f: _map(ui, f) and ui.find_bright("main_close", f, region=(1170, 40, 95, 86)),
                lambda f: _list(ui, f) or _pending(ui, f) or _popup(ui, f), description="退出主线地图")
            if _pending(ui, frame) or _popup(ui, frame):
                continue
            return "done"

        def second(f):
            if _map(ui, f) and not _pending(ui, f) and _stamina(f) in (stamina, stamina + 1):
                if ui.find_bright("main_second", f, region=(315, 150, 188, 95)):
                    return (360, 270, 96, 90)

        frame = ui.navigate(second, lambda f: _detail(ui, f) or _pending(ui, f) or _popup(ui, f),
                            description="第九章第 2 图「記憶の残響」")
        if not _detail(ui, frame):
            continue
        event._sweep_stage(ui, COST, balances=_balances, label="主线", extra_result=lambda f: _popup(ui, f))
        previous = stamina
        _settle(ui)
    raise BattleError("主线扫荡达到次数上限")

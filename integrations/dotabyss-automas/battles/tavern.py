"""Play the five tavern turns on the verified free daily board."""

from .common import BattleError
from .tavern_campaign import campaign_confirmation, campaign_offer
from .tavern_board import decide_button, next_button, read_board, read_phase, read_turn, skill_button
from .tavern_policy import LOWER_SCORE_SKILLS, MAX_RESTARTS, all_buffed, choose_card, choose_skill, should_restart
from .tavern_scenes import (
    finish_tavern, finished_today, free_confirmation_visible, open_tavern, replay_visible, settlement_visible,
    skip_replay, start_tavern, tavern_visible,
)


def _board_phase(ui, frame, turn, phase):
    return read_turn(ui, frame) == turn and read_phase(ui, frame) == phase


def _board_at(ui, frame, turn, phase):
    board = read_board(ui, frame)
    return board if board and board.turn == turn and board.phase == phase else None


def _require_board(ui, frame):
    board = read_board(ui, frame)
    if board is None:
        raise BattleError("无法核对酒馆轮数、卡牌或角色增益", status="wrong_scene")
    return board


def _open_board(ui, *, restarted):
    frame = ui.read_scene()
    if read_turn(ui, frame) is None:
        frame = open_tavern(ui)
        if settlement_visible(ui, frame) or campaign_offer(ui, frame) or campaign_confirmation(ui, frame):
            finish_tavern(ui)
            return None
        if replay_visible(ui, frame):
            skip_replay(ui)
            ui.report("今天的免费酒馆已完成，跳过额外营业")
            return None
        if finished_today(ui, frame):
            ui.report("今天的免费酒馆已完成，跳过额外营业")
            return None
        if tavern_visible(ui, frame) or free_confirmation_visible(ui, frame):
            frame = start_tavern(ui, lambda frame: _board_at(ui, frame, 1, "cards"))
    board = _require_board(ui, frame)
    if restarted and (board.turn != 1 or board.phase != "cards"):
        raise BattleError("重开后酒馆未回到第1轮选牌", status="blocked")
    return board


def _pick_card(ui, board):
    turn = board.turn
    pick = choose_card(turn, board.cards, board.cells, scores=board.scores)
    if pick is None:
        raise BattleError(f"无法核对酒馆第{turn}轮的可选卡牌", status="wrong_scene")
    expected = board.cards[pick]

    def select(frame):
        current = _board_at(ui, frame, turn, "cards")
        if current and (live := current.cards[pick]):
            if (live.percent, live.category, live.floor) == (expected.percent, expected.category, expected.floor):
                return live.box
        return None

    def preview(frame):
        candidate = _board_at(ui, frame, turn, "preview")
        if candidate and candidate.selected == pick and (live := candidate.cards[pick]):
            return (live.percent, live.category) == (expected.percent, expected.category)
        return False

    return _require_board(ui, ui.navigate(select, preview, description=f"酒馆第{turn}轮卡牌预览"))


def _confirm_card(ui, board):
    turn, pick = board.turn, board.selected
    if pick is None or board.cards[pick] is None:
        raise BattleError(f"无法核对酒馆第{turn}轮已选卡牌")
    card = board.cards[pick]

    def confirm(frame):
        preview = _board_at(ui, frame, turn, "preview")
        if preview and preview.selected == pick:
            live = preview.cards[pick]
            if live and (live.percent, live.category) == (card.percent, card.category):
                return next_button(ui, frame)
        return None

    frame = ui.navigate(confirm, lambda frame: _board_at(ui, frame, turn, "skills"),
                        description=f"酒馆第{turn}轮选择角色", submit=True)
    return _require_board(ui, frame), card.percent


def _pick_skill(ui, board, percent):
    turn = board.turn

    def candidate(current):
        return choose_skill(turn, percent, current.cells, current.available, scores=current.scores)

    pick = candidate(board)
    if pick is None:
        # Proposals flip into view after the board itself is already readable.
        def ready(frame):
            current = _board_at(ui, frame, turn, "skills")
            return current is not None and current.selected == board.selected and candidate(current) is not None

        frame = ui.navigate(lambda _: None, ready, description=f"酒馆第{turn}轮可用角色技能", timeout=5)
        pick = candidate(_require_board(ui, frame))
    if pick in LOWER_SCORE_SKILLS and (turn >= 3 or (turn == 2 and percent == 5)):
        ui.report(f"第{turn}轮上排加分技能已用完，改用可用的下排加分技能")

    def select(frame):
        if _board_phase(ui, frame, turn, "skills"):
            return skill_button(ui, frame, pick)
        return None

    def selection(frame):
        current = _board_at(ui, frame, turn, "skills")
        return current and current.selected_skill == pick

    ui.navigate(select, selection, description=f"酒馆第{turn}轮角色技能预览")

    def confirm(frame):
        if selection(frame):
            return decide_button(ui, frame)
        return None

    def advanced(frame):
        if turn == 5:
            return settlement_visible(ui, frame)
        return _board_at(ui, frame, turn + 1, "cards")

    return ui.navigate(confirm, advanced, description=f"完成酒馆第{turn}轮", timeout=25, submit=True)


def _play_tavern(ui, restarts):
    board = _open_board(ui, restarted=bool(restarts))
    if board is None:
        return "done"
    for _ in range(board.turn, 6):
        if board.phase == "cards":
            if should_restart(board.turn, board.cells, restarts):
                return "restart"
            if board.turn == 4 and not all_buffed(board.cells):
                ui.report("酒馆已重开3次，第4轮仍有角色缺少增益，本次继续完成营业")
            board = _pick_card(ui, board)
        if board.phase == "preview":
            board, percent = _confirm_card(ui, board)
        else:
            card = board.cards[board.selected] if board.selected is not None else None
            if card is None:
                raise BattleError(f"无法核对酒馆第{board.turn}轮已经使用的卡牌")
            percent = card.percent
        frame = _pick_skill(ui, board, percent)
        if board.turn == 5:
            finish_tavern(ui)
            return "done"
        board = _require_board(ui, frame)
    raise BattleError("酒馆未结算", status="blocked")


def run(ui, restart):
    for restarts in range(MAX_RESTARTS + 1):
        result = _play_tavern(ui, restarts)
        if result != "restart":
            return result
        ui.report(f"酒馆第4轮增益未集齐，关闭游戏并重开（{restarts + 1}/{MAX_RESTARTS}）")
        ui = restart(ui)
    raise BattleError("酒馆重开状态异常", status="blocked")

"""Collect yellow presents above characters while panning the home map."""

from time import sleep

from .common import BattleError, CLAIM_NEXT, REWARD_TAP

# Leave fixed buttons, the rotating banner, and the navigation bar out of the
# search. Adjacent views overlap so a covered bubble can move into the clear.
MAP_AREAS = ((240, 52, 593, 237), (140, 222, 998, 244), (358, 405, 710, 214))
# At 1280x720 the camera moves within a diamond with half-diagonals
# of about 710 and 510 px. Three overlapping pans span each sloping side.
SE = (490, 245, 735, 420)
NW = (735, 420, 490, 245)
SW = (735, 245, 490, 420)
NE = (490, 420, 735, 245)
ALIGN = (350, 345, 875, 345)
CENTER = (980, 345, 260, 345)


def _route():
    # Align against the west tip from any initial position, then follow
    # the streets. Repeated pushes at a slope would slide into the next row.
    yield from [ALIGN] * 3
    yield from [SW] * 3
    for row in range(4):
        if row:
            yield NE
        yield from [NW if row % 2 == 0 else SE] * 3
    # Re-align before the final pass through the plaza. Diagonal swipes can
    # lose distance to edge clamping, especially after a reward animation.
    yield from [ALIGN] * 3
    yield CENTER


def _gift(ui, frame):
    if ui.home_visible(frame):
        for area in MAP_AREAS:
            if box := ui.find("character_gift", frame, region=area, threshold=.88):
                return box


def _reward(ui, frame):
    return (ui.find_bright("character_reward", frame, region=(475, 65, 330, 230), threshold=.85)
            and ui.find_bright("common_claim_next", frame, region=CLAIM_NEXT, threshold=.85))


def _claim(ui, box):
    # Characters bob and walk. Retain the initial hit box for ClickRetry
    # while the gift still overlaps it, and never click an old location.
    x, y, w, h = box

    def target(frame):
        current = _gift(ui, frame)
        if current and abs(current[0] - x) < w // 2 and abs(current[1] - y) < h // 2:
            return box
        return current

    ui.navigate(target, lambda f: _reward(ui, f), description="角色礼物奖励", submit=True)
    return ui.navigate(lambda f: _reward(ui, f) and REWARD_TAP, ui.home_visible,
                       description="领取角色礼物后返回主城")


def run(ui):
    ui.home()
    count = 0
    for direction in (None, *_route()):
        if direction:
            ui.swipe(*direction, duration=480)
            sleep(.65)
        frame = ui.read_scene()
        if not ui.home_visible(frame):
            raise BattleError("寻找角色礼物时未能确认主城", status="wrong_scene")
        while box := _gift(ui, frame):
            if count >= 50:
                raise BattleError("角色礼物领取达到上限")
            frame = _claim(ui, box)
            count += 1
            ui.report(f"已领取第 {count} 份角色礼物")

    ui.report(f"主城地图搜索完成，领取角色礼物 {count} 份")
    return "done" if count else "skipped"

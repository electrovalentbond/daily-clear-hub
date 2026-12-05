"""Claim the daily 0 DMM-point pack using the shop's visible labels."""

from time import monotonic

import numpy as np

from .common import BattleError
from .numbers import read_number


SHOP_TAB = (420, 610, 130, 85)
SHOP_ENTRY = (960, 480, 190, 123)
CATALOG_TITLE = (510, 8, 182, 48)
CATEGORY = (20, 92, 190, 518)
DAILY_TAB = (415, 86, 650, 53)
CARDS = (234, 153, 1000, 437)
FIRST_ROW_PRICES = ((243, 367, 316, 70), (579, 367, 316, 70), (915, 367, 316, 70))
LISTED_PRICE_WIDTH = 228
DIALOG_TITLE = (530, 21, 220, 52)
DIALOG_PRODUCT = (483, 71, 280, 62)
DIALOG_PRICE = (651, 565, 440, 44)
DIALOG_CANCEL = (425, 610, 225, 68)
DIALOG_PURCHASE = (635, 607, 227, 81)
RECEIPT_TITLE = (505, 20, 267, 257)
RECEIPT_OK = (520, 410, 241, 280)


def _catalog(ui, frame):
    return _bright_match(ui, "free_pack_catalog_title", frame, CATALOG_TITLE)


def _bright_match(ui, name, frame, region, *, threshold=0.90):
    box = ui.find(name, frame, region=region, threshold=threshold)
    if box:
        x, y, width, height = box
        # 避免屏幕变暗后仍识别到浮层后面的选中页签或弹窗标题。
        if np.quantile(frame[y:y + height, x:x + width].min(axis=2), 0.95) >= 200:
            return box
    return None


def _daily_active(ui, frame):
    return _bright_match(ui, "free_pack_daily_active", frame, DAILY_TAB)


def _daily_listing(ui, frame):
    return _catalog(ui, frame) and _daily_active(ui, frame)


def _card(ui, frame):
    return ui.find("free_pack_card", frame, region=CARDS)


def _scroll_thumb_top(frame):
    track = frame[144:596, 1240:1245].min(axis=2)
    bright_rows = (track >= 165).sum(axis=1) >= 4
    run = np.flatnonzero(np.convolve(bright_rows, np.ones(12, dtype=int), mode="valid") == 12)
    return 144 + int(run[0]) if run.size else None


def _no_free_offer(ui, frame):
    thumb = _scroll_thumb_top(frame)
    if thumb is None or not 144 <= thumb <= 147:
        return False

    paid_offers = 0
    for region in FIRST_ROW_PRICES:
        label = ui.find("free_pack_price_label", frame, region=region)
        if label is None:
            x, y, w, h = region
            blue, green, red = np.moveaxis(frame[y:y + h, x:x + w], 2, 0)
            # A visible price button with unreadable currency should not count as an empty slot.
            if np.mean((blue < 90) & (green >= 130) & (red >= 210)) > 0.15:
                return False
            continue
        if _listed_points(frame, label, LISTED_PRICE_WIDTH, max_difference=0.30) in (None, 0):
            return False
        paid_offers += 1
    return paid_offers >= 2


def _wait_for_daily_offers(ui, frame):
    for _ in range(3):
        if not _daily_listing(ui, frame) or _card(ui, frame):
            break
        thumb = _scroll_thumb_top(frame)
        if thumb is None or thumb <= 147:
            break
        ui.swipe(1040, 225, 1040, 553)
        frame = ui.navigate(lambda _: None, lambda current: _daily_listing(ui, current),
                            description="返回每日礼包列表顶部", timeout=6)

    absent_since = None

    def loaded(frame):
        nonlocal absent_since
        if _daily_listing(ui, frame):
            card = _card(ui, frame)
            if card:
                absent_since = None
                return _remaining(ui, frame, card) in (0, 1)
            if _no_free_offer(ui, frame):
                now = monotonic()
                if absent_since is None:
                    absent_since = now
                return now - absent_since >= 1.5
        absent_since = None
        return False

    return ui.navigate(lambda _: None, loaded, description="每日礼包列表及免费礼包状态")


def _clear_shop_dialog(ui, frame):
    if _bright_match(ui, "free_pack_dialog_title", frame, DIALOG_TITLE):
        return ui.navigate(
            lambda current: ui.find("free_pack_dialog_cancel", current, region=DIALOG_CANCEL, threshold=0.87)
            if _bright_match(ui, "free_pack_dialog_title", current, DIALOG_TITLE) else None,
            lambda current: _catalog(ui, current), description="取消上一次礼包购买确认",
        )
    # 领取回执会遮暗商店页签。此处用背后的商店标题确认回执所在界面。
    if ui.find("free_pack_catalog_title", frame, region=CATALOG_TITLE):
        ok = _close_receipt(ui, frame)
        if ok:
            return ui.navigate(lambda current: _close_receipt(ui, current),
                               lambda current: _catalog(ui, current), description="商店领取回执")
    return frame


def _open_daily_packs(ui):
    frame = _clear_shop_dialog(ui, ui.capture())
    if not (_catalog(ui, frame) or ui.find("free_pack_shop_entry", frame, region=SHOP_ENTRY)):
        ui.home()
    ui.navigate(
        lambda frame: ui.find("free_pack_shop_tab", frame, region=SHOP_TAB) if ui.home_visible(frame) else None,
        lambda frame: _catalog(ui, frame) or ui.find("free_pack_shop_entry", frame, region=SHOP_ENTRY),
        description="商店",
    )
    ui.navigate(
        lambda frame: ui.find("free_pack_shop_entry", frame, region=SHOP_ENTRY),
        lambda frame: _catalog(ui, frame),
        description="商店详情",
    )
    ui.navigate(
        lambda frame: ui.find("free_pack_category_idle", frame, region=CATEGORY, threshold=0.88)
        if _catalog(ui, frame) else None,
        lambda frame: _daily_active(ui, frame) or ui.find("free_pack_daily_idle", frame, region=DAILY_TAB),
        description="超值礼包分类",
    )
    return ui.navigate(
        lambda frame: ui.find("free_pack_daily_idle", frame, region=DAILY_TAB) if _catalog(ui, frame) else None,
        lambda frame: _daily_active(ui, frame),
        description="每日礼包页签",
    )


def _remaining(ui, frame, card):
    x, y, _, _ = card
    label = ui.find("free_pack_remaining", frame, region=(x + 147, y + 163, 105, 44), threshold=0.86)
    if not label:
        return None
    left, top, width, _ = label
    amount_left = left + width + 2
    unit = ui.find("free_pack_remaining_unit", frame, region=(amount_left + 11, top - 4, 38, 27), threshold=0.86)
    if not unit:
        return None
    return read_number(frame, (amount_left, top - 4, unit[0] - amount_left, 24), cutoff=0.72, min_height=10)


def _free_price_button(ui, frame, card):
    x, y, _, _ = card
    price = ui.find("free_pack_listed_price", frame, region=(x - 18, y + 197, 265, 62), threshold=0.92)
    if price and _listed_points(frame, price, price[2]) == 0:
        return price
    return None


def _listed_points(frame, label, button_width, *, max_difference=0.24):
    x, y, _, h = label
    blue, green, red = frame[y + 2, x + 3]
    if blue >= 90 or green < 130 or red < 210:
        return None
    # Read the whole amount so that a paid label ending in 0 cannot pass as free.
    digits = 255 - frame[y:y + h, x + 122:x + button_width]
    return read_number(digits, (0, 0, digits.shape[1], h), min_height=10, max_difference=max_difference)


def _confirm_amount(ui, frame):
    currency = _bright_match(ui, "free_pack_dialog_currency", frame, DIALOG_PRICE)
    if not currency:
        return None
    left, top, width, height = currency
    amount_left = left + width
    amount_width = DIALOG_PRICE[0] + DIALOG_PRICE[2] - amount_left
    if amount_width <= 0:
        return None
    # 价目栏右对齐。无论 DMM 标签如何左移，按实际位置读取后面的全部数字。
    return read_number(frame, (amount_left, top, amount_width, height), min_height=10)


def _confirm_purchase(ui, open_button=lambda _: None):
    def confirmation(frame):
        return _bright_match(ui, "free_pack_dialog_title", frame, DIALOG_TITLE)

    def buy_button(frame):
        if (confirmation(frame) and _bright_match(ui, "free_pack_dialog_product", frame, DIALOG_PRODUCT)
                and _confirm_amount(ui, frame) == 0):
            return ui.find("free_pack_dialog_purchase", frame, region=DIALOG_PURCHASE)
        return None

    frame = ui.navigate(
        open_button,
        confirmation,
        description="商店购买确认窗",
        timeout=12,
    )
    if not buy_button(frame):
        ui.navigate(lambda current: ui.find("free_pack_dialog_cancel", current, region=DIALOG_CANCEL, threshold=0.87)
                    if confirmation(current) else None,
                    lambda current: not confirmation(current), description="取消礼包购买确认", timeout=8)
        raise BattleError("未能核对购买确认中的每日免费礼包和 0 DMM 点数", status="blocked")

    ui.navigate(buy_button, lambda current: _close_receipt(ui, current) or _claimed_today(ui, current),
                description="每日免费礼包已领取或出现领取回执", timeout=25, submit=True)


def _free_listing_button(ui, frame):
    if _daily_listing(ui, frame):
        card = _card(ui, frame)
        if card and _remaining(ui, frame, card) == 1:
            return _free_price_button(ui, frame, card)
    return None


def _close_receipt(ui, frame):
    if _bright_match(ui, "free_pack_receipt", frame, RECEIPT_TITLE):
        return ui.find("free_pack_receipt_ok", frame, region=RECEIPT_OK)
    return None


def _claimed_today(ui, frame):
    if _daily_listing(ui, frame):
        card = _card(ui, frame)
        return _remaining(ui, frame, card) == 0 if card else _no_free_offer(ui, frame)
    return False


def _settle_purchase(ui):
    receipt_seen = False

    def find_receipt(frame):
        nonlocal receipt_seen
        ok = _close_receipt(ui, frame)
        receipt_seen = receipt_seen or bool(ok)
        return ok

    def confirmed(frame):
        return (receipt_seen and _daily_active(ui, frame)) or _claimed_today(ui, frame)

    try:
        ui.navigate(find_receipt, confirmed, description="每日免费礼包领取结果", timeout=25)
    except BattleError as exc:
        if exc.status != "wrong_scene":
            raise
        raise BattleError("已发起免费礼包领取，未能核实结果，请检查今日剩余次数", status="blocked") from exc


def run(ui):  # 执行本地领取每日免费礼包。
    frame = _wait_for_daily_offers(ui, _open_daily_packs(ui))
    card = _card(ui, frame)
    if not card:
        ui.report("每日礼包列表已加载，当前没有可领取的免费礼包")
        return "done"
    remaining = _remaining(ui, frame, card)  # 读取该商品独立的购买次数。
    if remaining == 0:  # 当天的免费次数已经用完。
        ui.report("每日免费礼包已领完（剩余 0 次）")
        return "done"
    price = _free_price_button(ui, frame, card) if remaining == 1 else None  # 入口同时要求一次免费次数和零点数。
    if not price:  # 无法证实免费时不触碰价格栏。
        raise BattleError("未能核对每日免费礼包剩余次数和 0 DMM 点数", status="blocked")  # 报告无法核对的条件。
    _confirm_purchase(ui, lambda current: _free_listing_button(ui, current))  # 打开确认窗，再核对商品与零点数。
    _settle_purchase(ui)  # 收起领取回执或核实免费次数扣除。
    return "done"  # 向调度器提交已领取的状态。

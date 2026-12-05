"""Claim the daily 0 DMM-point pack using the shop's visible labels."""

import numpy as np

from .common import BattleError
from .numbers import read_number


SHOP_TAB = (420, 610, 130, 85)
SHOP_ENTRY = (960, 480, 190, 123)
CATALOG_TITLE = (510, 8, 182, 48)
CATEGORY = (20, 92, 190, 518)
DAILY_TAB = (415, 86, 650, 53)
CARDS = (234, 153, 1000, 437)
DIALOG_TITLE = (530, 21, 220, 52)
DIALOG_PRODUCT = (483, 71, 280, 62)
DIALOG_PRICE = (651, 565, 440, 44)
DIALOG_CANCEL = (425, 610, 225, 68)
DIALOG_PURCHASE = (635, 607, 227, 81)
RECEIPT_TITLE = (505, 20, 267, 257)
RECEIPT_OK = (520, 410, 241, 280)


def _catalog(ui, frame):
    return ui.find("free_pack_catalog_title", frame, region=CATALOG_TITLE)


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


def _open_daily_packs(ui):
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
        lambda frame: ui.find("free_pack_category_idle", frame, region=CATEGORY) if _catalog(ui, frame) else None,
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
    return read_number(frame, (left + width + 2, top - 4, 17, 24), cutoff=0.72, min_height=10)


def _free_price_button(ui, frame, card):
    x, y, _, _ = card
    price = ui.find("free_pack_listed_price", frame, region=(x - 18, y + 197, 265, 62), threshold=0.92)
    if price:
        left, top, width, height = price
        # 价格栏为黄底黑字。读取该栏内完整的数字，避免把 500 的最后一位当作零。
        if read_number(255 - frame[top:top + height, left + 122:left + width], (0, 0, width - 122, height),
                       min_height=10) == 0:
            blue, green, red = frame[top + 2, left + 3]
            if blue < 90 and green >= 130 and red >= 210:
                return price
    return None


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


def _confirm_purchase(ui):
    frame = ui.navigate(
        lambda _: None,
        lambda frame: _bright_match(ui, "free_pack_dialog_title", frame, DIALOG_TITLE),
        description="商店购买确认窗",
        timeout=12,
    )
    product = _bright_match(ui, "free_pack_dialog_product", frame, DIALOG_PRODUCT)
    buy = ui.find("free_pack_dialog_purchase", frame, region=DIALOG_PURCHASE)
    if product and buy and _confirm_amount(ui, frame) == 0:
        ui.click_box(buy)
        return
    cancel = ui.find("free_pack_dialog_cancel", frame, region=DIALOG_CANCEL, threshold=0.87)
    if cancel:
        ui.click_box(cancel)
    raise BattleError("未能核对购买确认中的每日免费礼包和 0 DMM 点数", status="blocked")


def _close_receipt(ui, frame):
    if _bright_match(ui, "free_pack_receipt", frame, RECEIPT_TITLE):
        return ui.find("free_pack_receipt_ok", frame, region=RECEIPT_OK)
    return None


def _claimed_today(ui, frame):
    if _daily_active(ui, frame):
        card = ui.find("free_pack_card", frame, region=CARDS)
        return bool(card and _remaining(ui, frame, card) == 0)
    return False


def run(ui):  # 执行本地领取每日免费礼包。
    frame = _open_daily_packs(ui)  # 从主城进入商店的每日礼包页。
    card = ui.find("free_pack_card", frame, region=CARDS)  # 定位画面中的每日免费礼包商品。
    if not card:  # 未确认目标商品时停止操作。
        raise BattleError("未找到每日免费礼包")  # 将缺失的商品状态报告给调度器。
    remaining = _remaining(ui, frame, card)  # 读取该商品独立的购买次数。
    if remaining == 0:  # 当天的免费次数已经用完。
        return "skipped"  # 重跑时不会再点领取。
    price = _free_price_button(ui, frame, card) if remaining == 1 else None  # 入口同时要求一次免费次数和零点数。
    if not price:  # 无法证实免费时不触碰价格栏。
        raise BattleError("未能核对每日免费礼包剩余次数和 0 DMM 点数", status="blocked")  # 报告无法核对的条件。
    ui.click_box(price)  # 只打开通过两项检查的商品确认窗。
    _confirm_purchase(ui)  # 按下购买前再独立核对弹窗中的商品与零点数。
    ui.navigate(  # 收起领取回执并确认免费次数已经扣除。
        lambda frame: _close_receipt(ui, frame),  # 仅点击已识别的领取回执 OK。
        lambda frame: _claimed_today(ui, frame),  # 剩余次数显示为零才算领取完成。
        description="每日免费礼包领取结果",  # 超时报告需要核对的页面。
        timeout=25,  # 给购买与商店刷新留出时间。
    )  # 结束结算确认。
    return "done"  # 向调度器提交已领取的状态。

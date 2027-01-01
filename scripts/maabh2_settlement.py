"""Scoped MaaBH2 battle-settlement and rewards handoff fixes."""

DAILY_BATTLE_ENTRY = "关卡选择链_开始"
DAILY_REWARDS_ENTRY = "每日_开始"
_CONFIRM = "日常_点确定"
_LOOP = "日常_循环守卫"
_BATTLE_TAB = "日常_点战斗回判断"
_ACTIVITY_BACK = "日常_点活动返回"
_BATTLE_HOME = "日常_回首页"
_REWARDS_HOME = "每日_点首页"
_CHECK_HOME = "检测主界面"
_HOME_MARKER = "检测主界面_标志"
_RETRY = "Hub_日常_重试关闭战斗结算"
_CLOSED = "Hub_日常_确认战斗结算关闭"
_BATTLE_NAVIGATION_READY = "Hub_日常_结算关闭后识别导航"
_CLICK_BATTLE_TAB = "Hub_日常_确认后打开战斗菜单"
_ACTIVITY_NAVIGATION = "Hub_日常_确认可退出活动"
_AT_HOME = "Hub_日常_确认已回首页"
_REWARDS_RECOVER = "Hub_每日_关闭遗留战斗结算"
_REWARDS_RETRY = "Hub_每日_重试关闭战斗结算"
_REWARDS_READY = "Hub_每日_确认可返回首页"


def _ocr(expected: str, roi: list[int]) -> dict:
    return {"recognition": "OCR", "expected": [expected], "roi": roi}


_SETTLEMENT_TITLE = _ocr(r"^战\s*斗\s*结\s*算$", [525, 88, 390, 83])

CONFIRM_SETTLEMENT = {
    "type": "And",
    "param": {
        "all_of": [_SETTLEMENT_TITLE, _ocr(r"^确\s*定$", [480, 540, 690, 146])],
        "box_index": 1,
    },
}
_BATTLE_TAB_TEXT = _ocr(r"^战\s*斗$", [733, 67, 75, 31])
_FIND_HOME = {
    "recognition": "TemplateMatch",
    "template": ["shouye"],
    "threshold": 0.7,
    "order_by": "Score",
    "green_mask": True,
    "roi": [595, 0, 124, 115],
}


def _settlement_closed(next_nodes: list[str]) -> dict:
    # MaaFramework 5.16.1 only evaluates inverse at the entire pipeline node.
    # An inverse inside And would instead require the settlement title to be present.
    return {
        **_SETTLEMENT_TITLE,
        "inverse": True,
        "action": {"type": "DoNothing"},
        "next": next_nodes,
        "timeout": 6000,
        "post_delay": 0,
    }


def _click_confirm(next_nodes: list[str], message: str) -> dict:
    return {
        "recognition": CONFIRM_SETTLEMENT,
        # Reset the inherited offset. The OCR result already locates the label
        # inside the actual confirmation button, without the adjacent retry button.
        "action": {"type": "Click", "param": {"target_offset": [0, 0, 0, 0]}},
        "next": next_nodes,
        "on_error": [],
        "post_delay": 2000,
        "focus": {"Node.PipelineNode.Succeeded": message},
    }


# Battle can reopen the gift event directly, or reach it on any fallback
# card. Match the arrow itself so the upstream Click and direction stay intact.
_EVENT_BACK = {
    "type": "Or",
    "param": {"any_of": [
        {"recognition": "TemplateMatch", "template": ["huodongfanhui"],
         "threshold": 0.85, "order_by": "Score", "green_mask": True},
        {"recognition": "And", "box_index": 2, "all_of": [
            _ocr("好感度", [1050, 160, 165, 95]),
            _ocr("我的赠予", [925, 310, 225, 80]),
            {"recognition": "ColorMatch", "method": 4, "lower": [40, 48, 55],
             "upper": [90, 100, 115], "roi": [46, 29, 65, 45], "count": 350},
        ]},
    ]},
}

SETTLEMENT_OVERRIDES = {
    DAILY_BATTLE_ENTRY: {
        "关卡选择链_备用_点活动返回": {"recognition": _EVENT_BACK},
        **{f"关卡选择链_备用_返回{i}": {"recognition": _EVENT_BACK} for i in range(1, 5)},
        # All four direction options route the last fallback card to 结束.
        # One Back can still leave the chapter selector in front of the menu.
        "结束": _settlement_closed([_AT_HOME, _BATTLE_HOME, _ACTIVITY_BACK]),
        # User options own the battle wait/confirm timeout, Open Fight next,
        # bonus row/direction and maximum number of battles.
        _CONFIRM: _click_confirm(
            [_RETRY, _CLOSED], "已点击战斗结算的确定，等待返回",
        ),
        _RETRY: {
            **_click_confirm([_CLOSED], "战斗结算未关闭，已再点击一次确定"),
            "timeout": 6000,
            "focus": {
                "Node.PipelineNode.Failed": "战斗结算仍未关闭，停止本次清体力",
                "Node.PipelineNode.Succeeded": "战斗结算未关闭，已再点击一次确定",
            },
        },
        _CLOSED: _settlement_closed([_BATTLE_NAVIGATION_READY]),
        _BATTLE_NAVIGATION_READY: {
            "recognition": {
                "type": "Or",
                "param": {"any_of": [_FIND_HOME, _BATTLE_TAB_TEXT]},
            },
            "action": {"type": "DoNothing"},
            "next": [_LOOP],
            "focus": {"Node.PipelineNode.Succeeded": "✅ 完成一次战斗，已关闭结算"},
        },
        # User choices can enter this upstream fallback directly from the bonus
        # counter. Check the current screen instead of tapping a fixed point.
        _BATTLE_TAB: {
            **_settlement_closed([_AT_HOME, _CLICK_BATTLE_TAB]),
            "on_error": [_AT_HOME],
        },
        _CLICK_BATTLE_TAB: {
            **_BATTLE_TAB_TEXT,
            "action": {"type": "Click"},
            "post_delay": 1500,
            "timeout": 3000,
            "next": [_ACTIVITY_NAVIGATION],
            "on_error": [_AT_HOME],
        },
        _ACTIVITY_NAVIGATION: _settlement_closed([
            "日常_判断战斗主界面", _ACTIVITY_BACK, _BATTLE_HOME,
        ]),
        _ACTIVITY_BACK: {
            "recognition": _EVENT_BACK,
            "next": [_ACTIVITY_NAVIGATION],
            "on_error": [_AT_HOME],
        },
        _BATTLE_HOME: {
            "on_error": [_AT_HOME],
        },
        _CHECK_HOME: {"next": [_AT_HOME], "on_error": [_ACTIVITY_NAVIGATION]},
        _AT_HOME: {
            "recognition": {"type": "Or", "param": {"any_of": [_HOME_MARKER]}},
            "action": {"type": "DoNothing"},
        },
    },
    DAILY_REWARDS_ENTRY: {
        DAILY_REWARDS_ENTRY: {"next": [_REWARDS_RECOVER, _REWARDS_READY]},
        _REWARDS_RECOVER: {
            **_click_confirm(
                [_REWARDS_RETRY, _REWARDS_READY], "领奖前已点击遗留战斗结算的确定",
            ),
            "timeout": 6000,
        },
        _REWARDS_RETRY: {
            **_click_confirm([_REWARDS_READY], "领奖前已再次点击战斗结算的确定"),
            "timeout": 6000,
        },
        _REWARDS_READY: _settlement_closed([_REWARDS_HOME]),
    },
}

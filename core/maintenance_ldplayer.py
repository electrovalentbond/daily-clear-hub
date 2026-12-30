"""Bind the LDPlayer shutdown check only to selected native LDPlayer profiles."""

import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

from core.automas_backend import _check_success, _request, _uuid


def _records(info, field):
    values = info.get(field, [])
    if isinstance(values, str):
        values = json.loads(values)
    if not isinstance(values, list) or not all(isinstance(row, dict) for row in values):
        raise ValueError(f"模拟器 2.0 的 {field} 格式无效")
    return values


def is_ldplayer(info, index):
    if not str(index).isdecimal():
        return False
    if info.get("Type") == "ldplayer":
        return True
    if info.get("Type") != "emulator2":
        return False
    # Emulator 2.0 slot IDs are not the native indices. Resolve the selected
    # slot, since a single manager can hold both LDPlayer and MuMu.
    slots = [s for s in _records(info, "Slots") if str(s.get("slot")) == str(index)]
    if len(slots) != 1 or slots[0].get("state", "active") != "active" or not slots[0].get("pathId"):
        return False
    paths = [p for p in _records(info, "Paths") if p.get("pathId") == slots[0]["pathId"]]
    return len(paths) == 1 and paths[0].get("type") == "ldplayer"


def _configs(port, endpoint, payload):
    reply = _request(port, endpoint, payload)
    _check_success(reply, "读取雷电退出检查配置")
    if not isinstance(reply.get("data"), dict):
        raise ValueError("AUTO-MAS 返回的配置格式不兼容")
    return reply["data"]


def bind_shutdown_check(port: int, root: Path, script_id: str, log):
    profile = _configs(port, "/api/scripts/get", {"scriptId": script_id}).get(script_id)
    if not isinstance(profile, dict):
        raise ValueError("无法读取所选托管的模拟器绑定")
    binding = profile.get("Emulator") or {}
    emulator = binding.get("Id")
    if not emulator or emulator == "-":
        return
    devices = _configs(port, "/api/emulator/get", {"emulatorId": emulator})
    if not is_ldplayer(devices.get(emulator, {}).get("Info", {}), binding.get("Index")):
        return
    hook = root.resolve() / "scripts" / "ldplayer-after.ps1"
    if not hook.is_file() or not hook.with_name("ldplayer_after.py").is_file():
        raise ValueError("缺少雷电退出检查脚本")
    users = _configs(port, "/api/scripts/user/get", {"scriptId": script_id})
    enabled = False
    for uid, user in users.items():
        info = user.get("Info") if isinstance(user, dict) else None
        if not isinstance(info, dict):
            raise ValueError("无法读取账号的任务后脚本设置")
        current = info.get("ScriptAfterTask")
        label = info.get("Name") or uid
        if current:
            if PureWindowsPath(current) != PureWindowsPath(hook):
                log(f"{label} · 已有其他任务后脚本，保留原设置，未绑定雷电退出检查")
                continue
            state = "已启用" if info.get("IfScriptAfterTask") else "已手动停用"
            enabled |= bool(info.get("IfScriptAfterTask"))
            log(f"{label} · 雷电退出检查{state}")
            continue
        reply = _request(port, "/api/scripts/user/update", {
            "scriptId": script_id, "userId": _uuid(uid, "账号 ID"),
            "data": {"Info": {"ScriptAfterTask": str(hook), "IfScriptAfterTask": True}},
        })
        _check_success(reply, "绑定雷电退出检查")
        enabled = True
        log(f"{label} · 已绑定雷电退出检查")
    if enabled:
        # Re-running maintenance should also repair a previously failed hook.
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(hook.with_name("ldplayer_after.py")), "--recover"],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=30,
        )
        if result.returncode:
            raise ValueError(f"雷电退出检查失败 · {result.stderr.strip()}")
        log(result.stdout.strip())

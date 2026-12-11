from __future__ import annotations

import os
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from shutil import which
from typing import Any

from core.config_loader import GameConfig


PCR_PACKAGE = "com.bilibili.priconne"
PCR_LEGACY_REVISION = "d1eb2120599a5bc42ce934657f7788e1a8f0bfc3"
PCR_SOURCE_REVISION = "1578d7b9d9f68e4a2b2f857428fb2257a5a643ea"
PCR_DAILY_TASKS = (("schedule",), ("get_quest_reward",), ("get_gift", True))
_MANUAL_FIELDS = {"project_dir", "executable", "pcr_config"}


def _find_adb(tools_root: Path) -> Path | None:
    candidates = [tools_root / "platform-tools" / "adb.exe"]
    if on_path := which("adb"):
        candidates.append(Path(on_path))
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if sdk := os.environ.get(key):
            candidates.append(Path(sdk) / "platform-tools" / "adb.exe")
    if system_drive := os.environ.get("SystemDrive"):
        drive_root = Path(f"{system_drive}/")
        for folder in ("leidian", "LDPlayer"):
            candidates.append(drive_root / folder / "LDPlayer9" / "adb.exe")
    return next((path.resolve() for path in candidates if path.is_file()), None)


def _adb_output(adb: Path, *arguments: str) -> str:
    result = subprocess.run(
        [str(adb), *arguments], stdin=subprocess.DEVNULL, capture_output=True,
        encoding="utf-8", errors="replace", timeout=5,
    )
    return result.stdout if result.returncode == 0 else ""


def find_pcr_target(adb: Path, requested: str) -> str | None:
    serials = []
    for line in _adb_output(adb, "devices").splitlines():
        serial, _, state = line.partition("\t")
        if state.strip() == "device" and serial and (not requested or serial == requested):
            serials.append(serial)
    matches = []
    for serial in dict.fromkeys(serials):
        output = _adb_output(adb, "-s", serial, "shell", "pm", "path", PCR_PACKAGE)
        if any(line.startswith("package:/") for line in output.splitlines()):
            matches.append(serial)
    if len(matches) > 1:
        raise ValueError(
            "多个已连接的 ADB 设备安装了公主连结国服 B 服，请只保留目标设备，"
            "或设置 games.pcr.adb_serial。"
        )
    return matches[0] if matches else None


def discover_pcr(game: GameConfig, tools_root: Path) -> GameConfig | None:
    if game.backend == "pcr_script" and _MANUAL_FIELDS.intersection(game.options):
        return game

    tools_root = tools_root.resolve()
    legacy = tools_root / "pcr-script"
    versioned = tools_root / f"pcr-script-{PCR_SOURCE_REVISION[:7]}"
    candidates = [versioned, versioned / f"pcr-script-{PCR_SOURCE_REVISION}",
                  legacy, legacy / f"pcr-script-{PCR_LEGACY_REVISION}"]
    receipt = tools_root / "pcr-automas" / "local.json"
    if receipt.is_file():
        try:
            source = Path(json.loads(receipt.read_text(encoding="utf-8-sig"))["pcr_root"]).resolve()
            if source.is_relative_to(tools_root):
                candidates.insert(0, source)
        except (OSError, KeyError, TypeError, ValueError):
            pass
    project = next((candidate for candidate in candidates if (candidate / "daily_task.py").is_file()
                    and (candidate / ".venv" / "Scripts" / "python.exe").is_file()), None)
    if project is None:
        return None
    adb = _find_adb(tools_root)
    if adb is None:
        return None
    requested = game.options.get("adb_serial", "")
    if not isinstance(requested, str):
        raise ValueError("games.pcr.adb_serial 应为字符串")
    try:
        serial = find_pcr_target(adb, requested.strip())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"无法使用 {adb} 检查公主连结模拟器") from exc
    if serial is None:
        return None

    return configure_pcr(game, project, adb, serial, PCR_DAILY_TASKS)


def configure_pcr(
    game: GameConfig, project: Path, adb: Path, serial: str,
    tasks: tuple[tuple[Any, ...], ...], *, settings: dict[str, Any] | None = None,
) -> GameConfig:
    timeout = game.timeout if game.backend == "pcr_script" else 1800
    return replace(game, backend="pcr_script", timeout=timeout, options={
        **game.options,
        "project_dir": str(project),
        "executable": str(project / ".venv" / "Scripts" / "python.exe"),
        "_pcr_runtime_config": {
            **(settings or {}),
            "Extra": {"adb_path": str(adb), "adb_serial": serial, "dnpath": ""},
            "Gift": {"auto_dismantle": False},
            "Task": {1: [list(task) for task in tasks]},
        },
    })

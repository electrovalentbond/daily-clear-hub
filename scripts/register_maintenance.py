"""Register the two local AUTO-MAS maintenance profiles."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PureWindowsPath

from core.auto_setup import DEFAULT_TOOLS_ROOT
from core.automas_backend import DEFAULT_PORT, _check_health, _check_success, _request, _uuid, _validate_port


HUB_ROOT = Path(__file__).resolve().parents[1]
STATE_DIRECTORY = "maintenance-automas"
CONFIG_FILENAME = "maintenance.json"
DEFAULT_CONFIG = {"selected": [], "proxy": ""}
PROFILE_NAMES = {"check": "更新情况", "apply": "开始更新"}
DONE = "DCH_MAINT_DONE"
FAILED = "DCH_MAINT_FAILED"
_LOG_TIMESTAMP = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{6}"
SUCCESS_LOG = rf"(?m)^{_LOG_TIMESTAMP} {DONE}(?=\r?$)"
ERROR_LOG = rf"(?m)^{_LOG_TIMESTAMP} {FAILED}(?=\r?$)"


def _runner(hub_root: Path) -> Path:
    return hub_root / "integrations" / "maintenance-automas" / "run.py"


def _command_prefix(tools_root: Path, action: str, hub_root: Path) -> str:
    return f'-X utf8 -u "{_runner(hub_root).as_posix()}" {action} --tools-root "{tools_root.as_posix()}" --port '


def is_maintenance_profile(
    config: object, tools_root: Path, action: str | None = None, *, hub_root: Path = HUB_ROOT,
) -> bool:
    """Identify profiles by their launcher and root, independent of display names."""
    if not isinstance(config, dict):
        return False
    script = config.get("Script")
    info = config.get("Info")
    if not isinstance(script, dict) or not isinstance(info, dict):
        return False
    root = info.get("RootPath")
    arguments = script.get("Arguments")
    if (
        not isinstance(root, str)
        or not isinstance(arguments, str)
        or PureWindowsPath(root) != PureWindowsPath(tools_root / STATE_DIRECTORY)
        or script.get("SuccessLog") != SUCCESS_LOG
        or script.get("SuccessLogMode") != "Regex"
    ):
        return False
    run, _, _configure = arguments.partition("|")
    return any(
        run.lower().startswith((prefix := _command_prefix(tools_root, kind, hub_root)).lower())
        and run[len(prefix):].isascii()
        and run[len(prefix):].isdecimal()
        for kind in PROFILE_NAMES if action is None or action == kind
    )


def settings_for(tools_root: Path, port: int, action: str, *, hub_root: Path = HUB_ROOT) -> dict:
    state = tools_root / STATE_DIRECTORY
    run_arguments = _command_prefix(tools_root, action, hub_root) + str(port)
    config_arguments = _command_prefix(tools_root, "configure", hub_root) + str(port)
    return {
        "Info": {"Name": PROFILE_NAMES[action], "RootPath": str(state)},
        "Game": {"Enabled": False},
        "Run": {"RunTimeLimit": 15 if action == "check" else 90, "RunTimesLimit": 1},
        "Script": {
            "ScriptPath": str(hub_root / ".venv" / "Scripts" / "python.exe"),
            "Arguments": f"{run_arguments}|{config_arguments}",
            "IfTrackProcess": False,
            "ConfigPath": str(state / CONFIG_FILENAME),
            "ConfigPathMode": "File",
            "UpdateConfigMode": "Never",
            "LogPath": str(state / "logs" / action / "run-20000101-000000-000000.log"),
            "LogPathFormat": "run-%Y%m%d-%H%M%S-%f",
            "LogTimeStart": 1,
            "LogTimeEnd": 26,
            "LogTimeFormat": "%Y-%m-%d %H:%M:%S.%f",
            "SuccessLog": SUCCESS_LOG,
            "SuccessLogMode": "Regex",
            "ErrorLog": ERROR_LOG,
            "ErrorLogMode": "Regex",
        },
    }


def _ensure_state(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(content)
    except FileExistsError:
        if not path.is_file():
            raise


def register(tools_root: Path, port: int, *, hub_root: Path = HUB_ROOT) -> dict[str, str]:
    port = _validate_port(port)
    tools_root = tools_root.resolve()
    hub_root = hub_root.resolve()
    settings = {action: settings_for(tools_root, port, action, hub_root=hub_root) for action in PROFILE_NAMES}
    launcher = Path(settings["check"]["Script"]["ScriptPath"])
    if not launcher.is_file() or not _runner(hub_root).is_file():
        raise ValueError("找不到 Hub 虚拟环境或维护脚本，请先完成 Windows 安装。")
    _check_health(port)

    def request(endpoint: str, payload: dict, label: str) -> dict:
        reply = _request(port, f"/api/scripts/{endpoint}", payload)
        _check_success(reply, label)
        return reply

    scripts = request("get", {}, "读取维护托管列表")
    index = scripts.get("index")
    data = scripts.get("data")
    if not isinstance(index, list) or not isinstance(data, dict) or any(not isinstance(row, dict) for row in index):
        raise ValueError("AUTO-MAS 返回的托管列表格式不兼容")

    existing = {}
    for action, name in PROFILE_NAMES.items():
        matches = [
            script_id for row in index
            if row.get("type") == "GeneralConfig"
            and isinstance(script_id := row.get("uid"), str)
            and is_maintenance_profile(data.get(script_id), tools_root, action, hub_root=hub_root)
        ]
        if len(matches) > 1:
            raise ValueError(f"找到多个由当前 Hub 注册的「{name}」托管，请保留一个后重试。")
        existing[action] = _uuid(matches[0], "托管 ID") if matches else None

    _ensure_state(tools_root / STATE_DIRECTORY / CONFIG_FILENAME, json.dumps(DEFAULT_CONFIG, indent=2) + "\n")
    registered = {}
    for action, managed in settings.items():
        _ensure_state(Path(managed["Script"]["LogPath"]))
        script_id = existing[action]
        if script_id is None:
            script_id = _uuid(request("add", {"type": "General"}, "创建维护托管")["scriptId"], "托管 ID")
            request("update", {"scriptId": script_id, "data": managed}, "保存维护托管")
        elif data[script_id]["Script"]["Arguments"] != managed["Script"]["Arguments"]:
            request("update", {
                "scriptId": script_id, "data": {"Script": {"Arguments": managed["Script"]["Arguments"]}},
            }, "更新维护托管的连接参数")
        users = request("user/get", {"scriptId": script_id}, "读取维护账号")["data"]
        if not isinstance(users, dict):
            raise ValueError("AUTO-MAS 返回的维护账号格式不兼容")
        if not users:
            user_id = _uuid(request("user/add", {"scriptId": script_id}, "创建维护账号")["userId"], "账号 ID")
            request("user/update", {
                "scriptId": script_id,
                "userId": user_id,
                "data": {"Info": {"Name": "本机维护", "Base": "native", "Status": True}},
            }, "启用维护账号")
        registered[action] = script_id
    return registered


def main() -> int:
    parser = argparse.ArgumentParser(description="为本机 AUTO-MAS 注册组件维护托管")
    parser.add_argument("--tools-root", type=Path, default=DEFAULT_TOOLS_ROOT)
    parser.add_argument("--automas-port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    try:
        registered = register(args.tools_root, args.automas_port)
    except (KeyError, OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    for action, script_id in registered.items():
        print(f"AUTO-MAS 已配置「{PROFILE_NAMES[action]}」（{script_id}）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

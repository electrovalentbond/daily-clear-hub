"""Bind the Elysian Realm shop patch to existing AUTO-MAS Maa_bbb accounts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from core.auto_setup import DEFAULT_TOOLS_ROOT
from core.automas_backend import DEFAULT_PORT, _check_success, _request, _uuid, _validate_port, discover_automas


HUB_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER_MARKER = "# Daily Clear Hub Maa_bbb Elysian shop hook"


def _ps_literal(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _write_launcher(path: Path, hub_root: Path, python: Path, port: int, script_id: str) -> None:
    content = f"""{LAUNCHER_MARKER}
$ErrorActionPreference = 'Stop'
try {{
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    Set-Location -LiteralPath {_ps_literal(hub_root)}
    & {_ps_literal(python)} -X utf8 -m core.maabbb_elysian --automas-port {port} --script-id '{script_id}'
    exit $LASTEXITCODE
}} catch {{
    Write-Output ('Maa_bbb 往世乐土补丁启动失败（' + $_.Exception.Message + '）')
    exit 1
}}
""".encode("utf-8-sig")
    if path.exists():
        existing = path.read_bytes()
        if existing == content:
            return
        if not existing.startswith((LAUNCHER_MARKER + "\n").encode("utf-8-sig")):
            raise ValueError(f"任务前脚本路径已被其他文件使用（{path}）。")

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def register(
    tools_root: Path, port: int, *, script_id: str | None = None, hub_root: Path = HUB_ROOT, log=print,
) -> bool:
    """Return whether every selected profile and account was successfully registered."""
    port = _validate_port(port)
    selected = _uuid(script_id, "script_id") if script_id is not None else None
    hub_root = hub_root.resolve()
    python = hub_root / ".venv" / "Scripts" / "python.exe"
    if not python.is_file() or not (hub_root / "core" / "maabbb_elysian.py").is_file():
        raise ValueError("找不到 Hub 虚拟环境或乐土补丁。请先更新 Hub 并完成 Windows 安装。")

    profiles = [profile for profile in discover_automas(port, ("honkai3",))["honkai3"]
                if selected is None or profile.script_id == selected]
    if not profiles:
        raise ValueError("未找到匹配的 Maa_bbb 托管。请在 AUTO-MAS 导入崩坏 3 的 MFW 项目并配置账号。")

    complete = True
    launcher_root = tools_root.resolve() / "honkai3-automas"
    for profile in profiles:
        uid = profile.script_id
        label = f"「{profile.name}」（{uid}）"
        launcher = launcher_root / f"elysian-shop-{uid}.ps1"
        reply = _request(port, "/api/scripts/user/get", {"scriptId": uid})
        _check_success(reply, f"读取 {label} 的账号")
        users = reply.get("data")
        if not isinstance(users, dict):
            raise ValueError(f"AUTO-MAS 返回的 {label} 账号格式不兼容。")
        if not users:
            complete = False
            log(f"{label} 尚未配置账号。添加账号后请重新执行绑定命令。")
        for user_id, user in users.items():
            user_id = _uuid(user_id, "账号 ID")
            info = user.get("Info") if isinstance(user, dict) else None
            if not isinstance(info, dict):
                raise ValueError(f"AUTO-MAS 返回的 {label} 账号 {user_id} 格式不兼容。")
            account = f"{label} 的账号「{info.get('Name') or user_id}」"
            current = info.get("ScriptBeforeTask")
            same = isinstance(current, str) and PureWindowsPath(current) == PureWindowsPath(launcher)
            if current and not same:
                complete = False
                log(f"{account} 已设置其他任务前脚本，跳过绑定（{current}）。")
                continue

            _write_launcher(launcher, hub_root, python, port, uid)
            if same and info.get("IfScriptBeforeTask") is True:
                log(f"{account} 已启用乐土补丁（{launcher}）。")
                continue
            reply = _request(port, "/api/scripts/user/update", {
                "scriptId": uid,
                "userId": user_id,
                "data": {"Info": {"IfScriptBeforeTask": True, "ScriptBeforeTask": str(launcher)}},
            })
            _check_success(reply, f"绑定 {account} 的任务前脚本")
            log(f"{account} 已绑定并启用乐土补丁（{launcher}）。")
    return complete


def main() -> int:
    parser = argparse.ArgumentParser(description="为 AUTO-MAS 的 Maa_bbb 账号绑定往世乐土商店补丁")
    parser.add_argument("--tools-root", type=Path, default=DEFAULT_TOOLS_ROOT)
    parser.add_argument("--automas-port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--script-id", help="只绑定指定 AUTO-MAS 托管的账号")
    args = parser.parse_args()
    try:
        return 0 if register(args.tools_root, args.automas_port, script_id=args.script_id) else 1
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

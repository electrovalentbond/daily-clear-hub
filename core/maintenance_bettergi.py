"""Read and update an existing BetterGI installation with its official installer."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import mkdtemp


_RELEASE_URL = "https://github.com/babalae/better-genshin-impact/releases/download/"
_VERSION = re.compile(r"v?(\d+\.\d+\.\d+)(?:[-.]?(alpha|beta|rc)[.-]?(\d+))?", re.I)
_STAGES = {"alpha": 0, "beta": 1, "rc": 2, "": 3}
_INSTALL_TIMEOUT = 30 * 60


def _powershell(command: str, *, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference = 'Stop'; "
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            + command,
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=30,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.stdout.strip()


def read_version(root: Path) -> str:
    executable = root / "BetterGI.exe"
    if not executable.is_file():
        raise ValueError(f"找不到 BetterGI.exe：{executable}")
    try:
        version = _powershell(
            "(Get-Item -LiteralPath $env:DCH_BETTERGI_EXECUTABLE).VersionInfo.ProductVersion",
            env={**os.environ, "DCH_BETTERGI_EXECUTABLE": str(executable.resolve())},
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"无法读取 BetterGI.exe 的产品版本：{executable}") from error
    if not version:
        raise ValueError(f"BetterGI.exe 未声明产品版本：{executable}")
    return version.split("+", 1)[0].strip()


def _version_key(version: str) -> tuple[tuple[int, ...], int, int]:
    match = _VERSION.fullmatch(version)
    if not match:
        raise ValueError(f"无法识别 BetterGI 版本：{version}")
    number, stage, sequence = match.groups()
    return tuple(map(int, number.split("."))), _STAGES[(stage or "").lower()], int(sequence or 0)


def _official_installer(release: dict) -> tuple[str, str, str, int, str]:
    tag = release.get("tag_name")
    if (
        not isinstance(tag, str)
        or not re.fullmatch(r"v?\d+\.\d+\.\d+", tag)
        or release.get("prerelease")
        or release.get("draft")
    ):
        raise ValueError("BetterGI 更新需要官方正式版")
    version = tag.removeprefix("v")
    name = f"BetterGI.Install.{version}.exe"
    url = f"{_RELEASE_URL}{tag}/{name}"
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError("BetterGI 官方发行版没有安装器清单")
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"BetterGI 官方发行版中无法找到唯一的 {name}")
    asset = matches[0]
    digest = asset.get("digest")
    size = asset.get("size")
    if (
        asset.get("browser_download_url") != url
        or not isinstance(digest, str)
        or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest)
        or type(size) is not int
        or size <= 0
    ):
        raise ValueError("BetterGI 官方安装器的下载地址、SHA-256 或大小无效")
    return version, name, url, size, digest[7:].lower()


def _require_x64(path: Path) -> None:
    with path.open("rb") as handle:
        header = handle.read(64)
        if len(header) == 64 and header.startswith(b"MZ"):
            header_offset = int.from_bytes(header[60:64], "little")
            if 64 <= header_offset <= path.stat().st_size - 6:
                handle.seek(header_offset)
                if handle.read(6) == b"PE\0\0\x64\x86":
                    return
    raise ValueError(f"BetterGI 可执行文件不是 x64 Windows 程序：{path}")


def _assert_idle(root: Path) -> None:
    try:
        processes = json.loads(_powershell(
            "$processes = @(Get-CimInstance Win32_Process -Filter \"Name LIKE 'BetterGI%'\" "
            "| Select-Object Name, ExecutablePath); "
            "ConvertTo-Json -InputObject $processes -Compress"
        ))
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise RuntimeError("无法确认 BetterGI 及其安装器是否退出") from error
    if not isinstance(processes, list) or any(not isinstance(process, dict) for process in processes):
        raise RuntimeError("无法确认 BetterGI 及其安装器是否退出")
    for process in processes:
        name = str(process.get("Name") or "").casefold()
        installer = name.startswith("bettergi.install.")
        if not installer and name not in {"bettergi.exe", "bettergi.update.exe"}:
            continue
        executable = process.get("ExecutablePath")
        # A standalone installer may target this root even when its executable lives elsewhere.
        if not executable or installer or Path(executable).resolve().is_relative_to(root):
            raise RuntimeError("BetterGI 或其安装器仍在运行，请退出并等待安装结束后重试")


def apply_update(
    root: Path, release: dict, download: Callable[[str, Path], None], log: Callable[[str], None]
) -> str:
    """Install a verified official stable release into the existing directory."""
    root = root.resolve()
    target, name, url, size, digest = _official_installer(release)
    current = read_version(root)
    if _version_key(current) >= _version_key(target):
        return current
    _require_x64(root / "BetterGI.exe")
    _assert_idle(root)

    stage = Path(mkdtemp(prefix="daily-clear-bettergi-"))
    preserve_stage = False
    try:
        installer = stage / name
        log(f"正在下载 BetterGI {target} 官方安装器")
        download(url, installer)
        if installer.stat().st_size != size:
            raise ValueError("BetterGI 安装器大小与官方发行信息不符")
        with installer.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise ValueError("BetterGI 安装器 SHA-256 与官方发行信息不符")
        _require_x64(installer)

        _assert_idle(root)
        current = read_version(root)
        if _version_key(current) >= _version_key(target):
            return current
        log(f"正在将 BetterGI 更新至 {target}，沿用原安装目录")
        process = subprocess.Popen([str(installer), "-S", "-D", str(root)], cwd=stage)
        preserve_stage = True
        try:
            returncode = process.wait(timeout=_INSTALL_TIMEOUT)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f"等待 BetterGI 安装器完成超时。请先确认本次安装状态，安装器保留在 {installer}"
            ) from error
        if returncode:
            raise RuntimeError(f"BetterGI 安装器返回退出码 {returncode}，安装器保留在 {installer}")

        _assert_idle(root)
        installed = read_version(root)
        if _version_key(installed) != _version_key(target):
            raise RuntimeError(
                f"BetterGI 安装后版本未确认（当前 {installed}，目标 {target}），安装器保留在 {installer}"
            )
        _require_x64(root / "BetterGI.exe")
        preserve_stage = False
        return installed
    finally:
        if not preserve_stage:
            shutil.rmtree(stage, ignore_errors=True)

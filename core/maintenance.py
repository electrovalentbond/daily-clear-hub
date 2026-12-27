"""Discover and update the automation projects used by local AUTO-MAS profiles."""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

from core.automas_backend import (
    MAAEND_LEGACY_DIRECT_PROJECT, _ApiUnavailable, _MAA_PROJECTS, _check_health, _check_success,
    _request, _uuid, is_nkas_profile,
)
from core.maabbb_elysian import ACTION as MAA_BBB_PATCH_FILE, check_update as check_maabbb_patch
from core.maintenance_bettergi import apply_update as update_bettergi, read_version as bettergi_version
from core.maintenance_gakumas import register_comparison
from core.maintenance_github_release import public_latest_release, public_latest_tag
from core.maintenance_ldplayer import bind_shutdown_check
from core.maintenance_maabbb import official_release as maabbb_release, prepare_release as prepare_maabbb_release
from core.maintenance_maaend import (
    is_stock_project as is_stock_maaend, official_release as maaend_release, prepare_release as prepare_maaend_release,
)
from core.maintenance_m7a import M7A_REPO, M7A_ZIP, maintain_m7a
from core.maintenance_mas import UpdateReport, hsr_update, mfw_update, source_status, sync_source
from core.maintenance_mfw_archive import official_zip_release
from core.maintenance_network import UpdateHttpError, curl
from core.pcr_setup import PCR_LEGACY_REVISION
from scripts.gakumas_compare import PROJECTS as GAKUMAS_COMPARISONS, VERSION as GAKUMAS_COMPARISON_VERSION
from scripts.patch_maagakumas import COMPAT_MOUSE, SHOP_AGENT, SHOP_OVERLAY, pc_input


HUB_REPO = "electrovalentbond/daily-clear-hub"
REPOSITORIES = {
    "starrail": M7A_REPO,
    "honkai3": "miaojiuqing/Maa_bbb",
    "pcr": "Gibberer/pcr-script",
    "bhxy2": "freeze-12/MaaBH2",
    "endfield": "MaaEnd/MaaEnd",
    "nikke": "megumiss/NIKKEAutoScript",
    "gakumas": "SuperWaterGod/MaaGakumasu",
    "genshin": "babalae/better-genshin-impact",
    "zzz": "OneDragon-Anything/ZenlessZoneZero-OneDragon",
}
LOCAL_PROJECTS = {"pcr", "bhxy2", "nikke", "gakumas", "dotabyss"}
REVISION_PROJECTS = {"pcr", "zzz"}
_MFW_GITHUB_RATE_LIMIT = re.compile(r"github release.*\bhttp (?:403\b.*\brate limit\b|429\b)", re.IGNORECASE)
_MIRROR_CHECK_OFFLINE = re.compile(
    r"MirrorChyan update check failed:\s*(?:All connection attempts failed|ConnectTimeout|ConnectError)\b", re.I,
)
_HUB_ASSETS = {
    "nikke": lambda tag: f"NKAS_{tag}_full-cn.7z",
    "bhxy2": lambda tag: f"MaaBH2-{tag}-win-x64.zip",
    "gakumas": lambda tag: f"MaaGakumasu-win-x86_64-{tag}.zip",
}
_PUBLIC_RELEASE_ASSETS = {
    **_HUB_ASSETS,
    "starrail": lambda tag: M7A_ZIP,
    "honkai3": lambda tag: f"Maa_bbb-win-x86_64-{tag}.zip",
    "endfield": lambda tag: f"MaaEnd-win-x86_64-{tag}.zip",
    "genshin": lambda tag: f"BetterGI.Install.{tag.removeprefix('v')}.exe",
}
MODE_TEXT = {
    "mfw": "AUTO-MAS 项目更新",
    "maabbb": "Maa_bbb GitHub 正式版（检查乐土补丁）",
    "hsr": "AUTO-MAS 星铁程序更新",
    "bettergi": "BetterGI 正式版安装程序",
    "hub": "更新 Hub 并自动安装上游版本",
    "compare": "安装并导入固定版本的独立对照托管",
    "source": "由托管来源目录维护",
    "zzz": "更新入口在一条龙启动器",
    "maaend": "更新入口在 MaaEnd 专项托管",
}
MAINT_NAMES = {"check": "更新情况", "apply": "开始更新"}


@dataclass(frozen=True)
class Target:
    game: str
    script_id: str
    label: str
    mode: str
    current: str = ""
    source: Path | None = None
    follow: bool = False
    with_uu: bool = False
    engine: str = ""
    import_channel: str = ""
    github_stable: bool = False
    mirror_stable: bool = False

    @property
    def id(self) -> str:
        return f"{self.game}:{self.script_id}" + (f":{self.engine}" if self.engine else "")

    @property
    def selectable(self) -> bool:
        return self.mode in {"mfw", "maabbb", "hsr", "bettergi", "hub", "compare"}

    def view(self) -> dict:
        mode = "更新 Hub 并同步点渊" if self.game == "dotabyss" and self.mode == "hub" else MODE_TEXT[self.mode]
        return {"id": self.id, "label": self.label, "mode": mode, "selectable": self.selectable}


def comparison_targets() -> list[Target]:
    return [Target("gakumas-154", name, label, "compare", with_uu=with_uu)
            for with_uu, (name, label) in GAKUMAS_COMPARISONS.items()]


def absolute_path(value: object) -> Path | None:
    if isinstance(value, str) and value and (path := Path(value)).is_absolute():
        return path
    return None


def under(path: Path | None, root: Path) -> bool:
    return path is not None and path.resolve().is_relative_to(root.resolve())


def hub_source(game: str, path: Path | None, root: Path) -> bool:
    if not under(path, root):
        return False
    parts = path.resolve().relative_to(root.resolve()).parts
    first = parts[0].casefold() if parts else ""
    if game == "bhxy2":
        return first.startswith("maabh2-v")
    if game == "gakumas":
        return first.startswith("maagakumasu-v")
    adapter = {"pcr": "pcr-automas", "nikke": "nikke-automas", "dotabyss": "dotabyss-automas"}.get(game)
    return adapter is not None and first in {adapter, f"{adapter}-uu"}


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def hub_source_version(game: str, source: Path) -> str:
    if game in REVISION_PROJECTS:
        return str(read_json(source / "local.json").get(f"{game}_revision") or "")
    if game == "nikke":
        installed = absolute_path(read_json(source / "local.json").get("nkas_root"))
        return installed.name.removeprefix("NKAS-") if installed else ""
    return str(read_json(source / "interface.json").get("version") or "")


def read_profiles(port: int) -> list[tuple[str, str, dict]]:
    reply = _request(port, "/api/scripts/get", {})
    _check_success(reply, "读取托管列表")
    if not isinstance(reply.get("index"), list) or not isinstance(reply.get("data"), dict):
        raise ValueError("AUTO-MAS 托管列表格式不兼容")
    return [
        (entry["type"], uid, reply["data"][uid])
        for entry in reply["index"]
        if isinstance(entry, dict) and isinstance(entry.get("type"), str)
        and (uid := _uuid(entry.get("uid"), "托管 ID")) in reply["data"]
        and isinstance(reply["data"][uid], dict)
    ]


def preview_mfw_project(port: int, uid: str) -> dict | None:
    reply = _request(port, "/api/scripts/maafw/preview", {"scriptId": uid}, timeout=12)
    project = (reply.get("data") or {}).get("project")
    return project if reply.get("code") == 200 and isinstance(project, dict) else None


def mfw_target(port: int, uid: str, profile: dict, label: str, tools_root: Path) -> Target | None:
    project = preview_mfw_project(port, uid)
    if project is None:
        return None
    name = project.get("name")
    key = str(project.get("github") or "").rstrip("/").casefold() or f"name:{name}"
    game = "pcr" if key == "name:DailyClearPcr" else next(
        (game for game, keys in _MAA_PROJECTS.items() if key in keys), "",
    )
    if not game:
        return None
    try:
        status = source_status(port, uid)
    except _ApiUnavailable:
        raise
    except ValueError:
        status = None
    source = absolute_path((status or {}).get("sourcePath")) or absolute_path((profile.get("Info") or {}).get("Path"))
    if source is not None and source.name.casefold() == "interface.json":
        source = source.parent
    follow_configured = bool((profile.get("Embedded") or {}).get("FollowSource"))
    follow = follow_configured or bool((status or {}).get("sourceForm"))
    hub_install = game in LOCAL_PROJECTS and hub_source(game, source, tools_root)
    # Keep the previous Hub identity selectable until maintenance restores the stock project.
    restore_maaend = key == f"name:{MAAEND_LEGACY_DIRECT_PROJECT}"
    mode = "hub" if hub_install or restore_maaend else "mfw"
    if status is None or (mode == "mfw" and follow):
        mode = "source"
    if mode == "mfw" and not (project.get("github") or project.get("mirrorchyanRid")):
        mode = "source"
    if game == "honkai3":
        # The native MFW updater rejects FollowSource and source-form profiles.
        # Verify the exact archive we import for both installation styles.
        mode = "maabbb"
    current = str(project.get("version") or "")
    if game == "pcr":
        adapter = read_json(source / "local.json") if source else {}
        backing = absolute_path(adapter.get(f"{game}_root"))
        current = str(adapter.get(f"{game}_revision") or "")
        if backing is not None and (backing / ".git").exists():
            current = git_value(backing, "rev-parse", "HEAD")
        elif backing is not None and mode == "hub" and not current and "pcr-script" in backing.parts:
            current = PCR_LEGACY_REVISION
    update = profile.get("Update") or {}
    channel = str(update.get("Channel") or "stable").strip().casefold()
    update_source = str(update.get("Source") or "GitHub").strip().casefold()
    return Target(game, uid, label, mode, current, source, follow, str(name).startswith("DailyClearHubUu"),
                  import_channel=channel if mode == "maabbb" and not follow_configured else "",
                  github_stable=update_source == "github" and channel == "stable",
                  mirror_stable=update_source == "mirrorchyan" and channel == "stable")


def discover(port: int, tools_root: Path) -> list[Target]:
    _check_health(port)
    targets = []
    for kind, uid, profile in read_profiles(port):
        info = profile.get("Info") or {}
        label = str(info.get("Name") or uid)
        root = absolute_path(info.get("RootPath"))
        if kind == "MaaFWConfig":
            if target := mfw_target(port, uid, profile, label, tools_root):
                targets.append(target)
        elif kind == "HSRConfig":
            for engine, name in (("M7A", "三月七"), ("SRA", "SRA")):
                if source := absolute_path(info.get(f"{engine}Path")):
                    update = profile.get("Update") or {}
                    stable = (engine == "M7A" and update.get("M7ASource", "GitHub") == "GitHub"
                              and update.get("Channel", "stable") == "stable")
                    targets.append(Target("starrail", uid, f"{label} · {name}", "hsr", source=source,
                                          engine=engine, github_stable=stable))
        elif kind == "BetterGIConfig" and root:
            targets.append(Target("genshin", uid, label, "bettergi", source=root))
        elif kind == "ZzzOdConfig" and root:
            targets.append(Target("zzz", uid, label, "zzz", git_value(root, "rev-parse", "HEAD"), root))
        elif kind == "MaaEndConfig" and (root := root or absolute_path(info.get("Path"))):
            targets.append(Target("endfield", uid, label, "maaend", str(read_json(root / "interface.json").get("version") or ""), root))
        elif kind == "GeneralConfig" and root and is_nkas_profile(profile):
            current = hub_source_version("nikke", root)
            arguments = (profile.get("Script") or {}).get("Arguments") or ""
            mode = "hub" if hub_source("nikke", root, tools_root) else "source"
            targets.append(Target("nikke", uid, label, mode, current, root, with_uu="--uu" in arguments.split("|", 1)[0]))
    return targets


def default_proxy(port: int) -> str:
    reply = _request(port, "/api/setting/get", {})
    _check_success(reply, "读取更新代理设置")
    value = (reply.get("data", {}).get("Update") or {}).get("ProxyAddress") or ""
    if not isinstance(value, str):
        raise ValueError("AUTO-MAS 返回了无法识别的更新代理")
    return f"http://{value}" if value and "://" not in value else value


def set_update_proxy(port: int, target: Target, proxy: str) -> None:
    if target.mode == "mfw":
        endpoint = "/api/scripts/update"
        payload = {"scriptId": target.script_id, "data": {"Update": {"ProxyAddress": proxy}}}
    else:
        endpoint = "/api/setting/update"
        payload = {"data": {"Update": {"ProxyAddress": proxy}}}
    response = _request(port, endpoint, payload)
    if response.get("code") != 200 or response.get("status") != "success":
        raise ValueError("AUTO-MAS 未接受更新代理设置，请核对地址及托管状态")


def proxy_env(proxy: str) -> dict:
    env = os.environ.copy()
    if proxy:
        env.update({key: proxy for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")})
        env.update({"NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"})
        index = int(env.get("GIT_CONFIG_COUNT", "0"))
        env.update({"GIT_CONFIG_COUNT": str(index + 1), f"GIT_CONFIG_KEY_{index}": "http.proxy", f"GIT_CONFIG_VALUE_{index}": proxy})
    env.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "PYTHONIOENCODING": "utf-8"})
    return env


def git_value(root: Path, *command: str) -> str:
    try:
        reply = subprocess.run(["git.exe", "-C", str(root), *command], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return reply.stdout.strip() if reply.returncode == 0 else ""


def github_commit(repo: str, ref: str, env: dict) -> str:
    reply = subprocess.run(
        ["git.exe", "-c", "credential.helper=", "ls-remote", "--exit-code", f"https://github.com/{repo}.git", ref],
        env={**env, "GIT_TERMINAL_PROMPT": "0"}, stdin=subprocess.DEVNULL, capture_output=True, timeout=35,
    )
    if reply.returncode:
        raise ValueError(f"GitHub Git 查询提交失败（退出码 {reply.returncode}）· {repo}")
    match = re.fullmatch(rb"([0-9a-f]{40})\t" + re.escape(ref.encode("ascii")), reply.stdout.strip())
    if match is None:
        raise ValueError(f"GitHub Git 未返回唯一的 {ref} 提交 · {repo}")
    return match[1].decode("ascii")


def pull_hub(root: Path, env: dict, log) -> bool:
    origin = git_value(root, "remote", "get-url", "origin").casefold().removesuffix(".git")
    if origin not in {f"https://github.com/{HUB_REPO}", f"git@github.com:{HUB_REPO}", f"ssh://git@github.com/{HUB_REPO}"}:
        raise ValueError("Hub 的 origin 需要指向官方仓库，以便自动更新")
    if git_value(root, "branch", "--show-current") != "main":
        raise ValueError("请使用 Hub 的 main 分支应用更新")
    log("正在拉取 Daily Clear Hub 的 main 分支")
    before = git_value(root, "rev-parse", "HEAD")
    reply = subprocess.run(["git.exe", "-C", str(root), "pull", "--ff-only", "origin", "main"],
                           stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=180)
    if reply.returncode:
        raise ValueError("Hub 无法快进更新，请检查 Git 的网络或本地改动")
    after = git_value(root, "rev-parse", "HEAD")
    log(f"当前 Hub 提交 {after[:7]}")
    return before != after


def ensure_profiles_idle(port: int, script_ids: set[str]) -> None:
    tasks = _request(port, "/api/dispatch/runtime-snapshot").get("tasks")
    if not isinstance(tasks, list) or any(not isinstance(task, dict) for task in tasks):
        raise ValueError("AUTO-MAS 未返回运行中任务，无法确认更新文件是否空闲")
    if any(task.get("scriptId") in script_ids for task in tasks):
        raise ValueError("目标托管正在运行，等它结束后重试更新")


def install_hub_game(root: Path, tools_root: Path, port: int, game: str, with_uu: bool, env: dict, log, upstream=None) -> dict:
    with TemporaryDirectory(prefix="dch-maintenance-") as temporary:
        result = Path(temporary) / "result.json"
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(root / "scripts" / "setup-windows.ps1"), "-Games", game,
                   "-ToolsRoot", str(tools_root), "-AutoMasPort", str(port), "-ResultFile", str(result)]
        if with_uu:
            command += ["-WithUu"]
        if upstream:
            version, digest = upstream
            command += ["-UpstreamVersion", version]
            if digest:
                command += ["-UpstreamHash", digest]
            log(f"{game} · 安装上游 {version[:12]} 并应用 Hub 配置")
        else:
            log(f"正在安装 Hub 固定版本（{game}）")
        # Windows PowerShell must discover its own modules even when the
        # maintenance process inherited PowerShell 7's module search path.
        setup_env = {key: value for key, value in env.items() if key.upper() != "PSMODULEPATH"}
        process = subprocess.run(command, cwd=root, env=setup_env, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
        if process.returncode:
            if b"SHA-256 mismatch" in process.stderr:
                raise ValueError("发布包 SHA-256 校验失败，已停止安装")
            if b"Download failed" in process.stderr:
                raise ValueError("上游发布包下载失败，请检查网络后重试")
            if b"DCH_INCOMPATIBLE" in process.stderr:
                raise ValueError("上游项目结构或补丁不兼容，请先修改 Hub 适配后再更新")
            raise ValueError(f"Hub 安装步骤失败（PowerShell {process.returncode}），可用同一仓库的安装命令检查具体原因")
        return read_json(result).get(game, {})


def shortcut_root(game: str, source: Path | None) -> Path | None:
    key = {"nikke": "nkas_root", "pcr": "pcr_root"}.get(game)
    if key and source:
        return absolute_path(read_json(source / "local.json").get(key))
    return source


def update_shortcuts(tools_root: Path, previous: Path | None, current: Path | None, log) -> None:
    if os.name != "nt" or not previous or not current or previous == current:
        return
    try:
        root = tools_root.resolve()
        old, new = previous.resolve(), current.resolve()
        if (old == new or root in (old, new) or not old.is_relative_to(root)
                or not new.is_relative_to(root) or not new.is_dir() or not old.is_dir()):
            return
        script = Path(__file__).resolve().parents[1] / "scripts" / "update_desktop_shortcuts.ps1"
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(script), "-Previous", str(old), "-Current", str(new)],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
        )
        count = result.stdout.splitlines().count(b"UPDATED")
        if count:
            log(f"已切换 {count} 个桌面快捷方式到 {new.name}")
        if result.returncode:
            log("部分桌面快捷方式未能切换，请检查快捷方式目标")
    except (OSError, RuntimeError, subprocess.SubprocessError):
        log("桌面快捷方式检查失败，请检查快捷方式目标")


def apply_hub(root: Path, tools_root: Path, port: int, targets: list[Target], env: dict, log, upstream=None) -> str:
    game = targets[0].game
    ensure_profiles_idle(port, {item.script_id for item in targets})
    previous = {t.script_id: shortcut_root(game, t.source) for t in targets}
    install = install_hub_game(root, tools_root, port, game, any(item.with_uu for item in targets), env, log, upstream)
    base_source = absolute_path(install.get("source"))
    installed_version = hub_source_version(game, base_source) if under(base_source, tools_root) else ""
    if upstream:
        expected = upstream[0]
        if game in REVISION_PROJECTS:
            matches = installed_version == expected
        else:
            matches = version_tuple(installed_version) == version_tuple(expected)
        if not matches:
            raise ValueError(f"安装版本核对失败，预期 {expected}，实际 {installed_version or '未知'}")
    if game == "endfield":
        candidate = version_tuple(installed_version)
        if candidate is None or not is_stock_maaend(read_json(base_source / "interface.json")):
            raise ValueError("安装完成，但未找到可同步的原版 MaaEnd")
        for target in targets:
            current_version = version_tuple(target.current)
            if current_version is None or current_version > candidate:
                raise ValueError(f"{target.label} · 当前版本 {target.current or '未知'} 无法切换到原版 {installed_version}")
    if game == "nikke":
        log("已刷新 NKAS 本机适配器和托管配置")
        update_shortcuts(tools_root, previous[targets[0].script_id], shortcut_root(game, base_source), log)
    else:
        for target in targets:
            source = absolute_path(install.get("uu")) if target.with_uu else base_source
            if not under(source, tools_root) or not (source / "interface.json").is_file():
                raise ValueError("安装完成，但未找到本轮安装的 MFW 来源目录")
            current = target.source
            same = current is not None and current.resolve() == source.resolve()
            sync_source(port, target.script_id, None if same and target.follow else source)
            if game == "gakumas":
                status = source_status(port, target.script_id)
                copy = absolute_path(status.get("copyPath"))
                if copy is None or status.get("copyHealthy") is not True:
                    raise ValueError(f"{target.label} · 无法核对学偶运行副本")
                project = read_json(copy / "interface.json")
                if (not installed_version or project.get("version") != installed_version
                        or pc_input(project)["mouse"] != COMPAT_MOUSE):
                    raise ValueError(f"{target.label} · 学偶同步版本或 DMM 鼠标补丁核对失败")
                shop = read_json(source / SHOP_OVERLAY)
                if not shop or read_json(copy / SHOP_OVERLAY) != shop:
                    raise ValueError(f"{target.label} · 学偶商店弹窗补丁同步核对失败")
                if (copy / SHOP_AGENT).read_bytes() != (source / SHOP_AGENT).read_bytes():
                    raise ValueError(f"{target.label} · 好友币识别补丁同步核对失败")
                log(f"{target.label} · 已核对 {installed_version} DMM 鼠标补丁 {COMPAT_MOUSE}、商店和好友币补丁")
            elif game == "dotabyss":
                expected = hub_source_version(game, root / "integrations" / "dotabyss-automas")
                project = preview_mfw_project(port, target.script_id) or {}
                if not expected or installed_version != expected or project.get("version") != expected:
                    raise ValueError(f"{target.label} · 点渊同步版本与 Hub 不一致，预期 {expected}")
                log(f"{target.label} · 已同步 Hub 点渊 {expected}")
            elif game == "endfield":
                project = preview_mfw_project(port, target.script_id) or {}
                if (not is_stock_maaend(project)
                        or version_tuple(str(project.get("version") or "")) != candidate):
                    raise ValueError(f"{target.label} · 恢复原版 MaaEnd 后核对失败，预期 {installed_version}")
                log(f"{target.label} · 已恢复原版 MaaEnd {installed_version}")
            else:
                log(f"{target.label} · 已同步 Hub 安装的版本和资源")
            update_shortcuts(tools_root, previous[target.script_id], shortcut_root(game, source), log)
            if game in {"bhxy2", "pcr"}:
                ensure_profiles_idle(port, {target.script_id})
                bind_shutdown_check(port, root, target.script_id, log)
    return installed_version


def apply_comparisons(root: Path, tools_root: Path, port: int, targets: list[Target], env: dict, log) -> None:
    install = install_hub_game(root, tools_root, port, "gakumas-154", any(item.with_uu for item in targets), env, log)
    profiles = read_profiles(port)
    for target in targets:
        source = absolute_path(install.get("uu" if target.with_uu else "source"))
        if not under(source, tools_root):
            raise ValueError(f"{target.label} · 安装完成，但未找到独立的对照项目来源")
        script_id = register_comparison(port, source, target.with_uu, profiles)
        project = preview_mfw_project(port, script_id) or {}
        if project.get("name") != target.script_id or project.get("version") != GAKUMAS_COMPARISON_VERSION:
            raise ValueError(f"{target.label} · 已导入，托管版本核对失败（{script_id}）")
        log(f"{target.label} · 已导入 AUTO-MAS 托管 {script_id}")


def version_tuple(value: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v?(\d+(?:\.\d+)+)", value.strip())
    return tuple(map(int, match[1].split("."))) if match else None


def version_state(current: str, latest: str, *, revision: bool = False) -> str:
    if not current or not latest:
        return "无法确认版本差异"
    if revision:
        return "当前提交与上游一致" if latest.startswith(current) else "上游提交有变化"
    local, remote = version_tuple(current), version_tuple(latest)
    if local is None or remote is None:
        return "有不同版本" if current != latest else "版本一致"
    return "有新版" if remote > local else "已是最新或本机版本较新"


def maabbb_copy_file(port: int, uid: str) -> Path:
    status = source_status(port, uid)
    view = absolute_path(status.get("copyPath"))
    if view is None or status.get("copyHealthy") is not True:
        raise ValueError(f"无法核对 Maa_bbb 的运行副本（托管 {uid}，copyPath={status.get('copyPath')!r}）")
    file = view / MAA_BBB_PATCH_FILE
    if not under(file, view):
        raise ValueError(f"Maa_bbb 补丁文件不在运行副本内：{file}")
    return file


def maintain_maabbb(action, port, tools_root, target, release, tag_source, stages, env, log, siblings):
    tag = release.tag
    current = version_tuple(target.current)
    candidate = version_tuple(tag)
    label = f"{target.label} · Maa_bbb 托管 {target.script_id} · 本机 {target.current or '来源未声明版本'} → GitHub {tag}"
    log(label)
    if target.current and current is None:
        raise ValueError(f"无法与 GitHub 正式版比较本机版本 {target.current!r}")
    if current is not None and current > candidate:
        log(f"{target.label} · 本机版本较新")
        return

    old_file = maabbb_copy_file(port, target.script_id)
    with TemporaryDirectory(prefix="dch-maabbb-tag-") as stage:
        incoming = Path(stage) / MAA_BBB_PATCH_FILE.name
        incoming.write_bytes(tag_source())
        check_maabbb_patch(old_file, incoming)
    if current == candidate:
        log(f"{target.label} · 已是最新，乐土补丁文件校验通过")
        return
    if action == "check":
        log(f"{target.label} · 有新版，发行标签的乐土补丁文件校验通过")
        return

    affected = {target.script_id, *(item.script_id for item in siblings)}
    ensure_profiles_idle(port, affected)
    if tag not in stages:
        stages[tag] = prepare_maabbb_release(
            release, tools_root, lambda url, path: curl(url, env, destination=path),
            lambda path: check_maabbb_patch(old_file, path), log,
        )
    source = stages[tag]
    ensure_profiles_idle(port, affected)
    project = preview_mfw_project(port, target.script_id)
    if project and version_tuple(str(project.get("version") or "")) == candidate:
        check_maabbb_patch(maabbb_copy_file(port, target.script_id), source / MAA_BBB_PATCH_FILE)
        log(f"{target.label} · 已同步至 {tag}，乐土补丁文件校验通过")
        return
    if project is None or str(project.get("version") or "") != target.current:
        raise ValueError("Maa_bbb 托管版本在检查后发生变化，请重新运行开始更新")
    check_maabbb_patch(maabbb_copy_file(port, target.script_id), source / MAA_BBB_PATCH_FILE)
    for sibling in siblings:
        # A public-channel import can become the next payload for siblings
        # even if they were not individually selected for reimport.
        log(f"{target.label} · 核对同渠道 Maa_bbb 托管 {sibling.label}（{sibling.script_id}）")
        check_maabbb_patch(maabbb_copy_file(port, sibling.script_id), source / MAA_BBB_PATCH_FILE)
    log(f"{target.label} · 导入已校验的 GitHub 发行包 {tag} 到现有托管")
    sync_source(port, target.script_id, source)
    project = preview_mfw_project(port, target.script_id) or {}
    installed = str(project.get("version") or "")
    if version_tuple(installed) != candidate:
        raise ValueError(f"Maa_bbb 导入后版本核对失败（目标 {tag}，托管当前 {installed or '未知'}，来源 {source}）")
    check_maabbb_patch(source / MAA_BBB_PATCH_FILE, maabbb_copy_file(port, target.script_id))
    update_shortcuts(tools_root, target.source, source, log)
    log(f"{target.label} · 已更新至 {tag}，乐土补丁文件校验通过 · 来源 {source}")


def native_update(action: str, port: int, target: Target, log) -> tuple[UpdateReport, str]:
    apply = action == "apply"
    if target.mode == "hsr":
        report = hsr_update(port, target.script_id, target.engine, apply, log)
        if (target.engine == "M7A" and target.github_stable and not report.updated and not report.latest
                and re.search(r"\b(?:403 rate limit exceeded|429 too many requests)\b", report.reason, re.I)):
            return report, "GitHub 查询被限流"
        return report, ""

    machine = os.environ.get("PROCESSOR_ARCHITEW6432") or platform.machine()
    can_use_release = (target.game == "endfield" and (target.github_stable or target.mirror_stable)
                       and machine.casefold() in {"amd64", "x86_64"})
    try:
        report = mfw_update(port, target.script_id, apply, log)
    except _ApiUnavailable:
        # An install may still be running. Never start a second import.
        raise
    except ValueError as exc:
        if not can_use_release or not _MIRROR_CHECK_OFFLINE.search(str(exc)):
            raise
        return UpdateReport(target.current, "", False, False), "Mirror 酱连接失败"
    if can_use_release and not report.updated:
        if _MIRROR_CHECK_OFFLINE.search(report.reason):
            return report, "Mirror 酱连接失败"
        if target.github_stable and _MFW_GITHUB_RATE_LIMIT.search(report.reason):
            return report, "GitHub 查询被限流"
    return report, ""


def maintain_maaend_public(action, port, tools_root, target, report, release, stages, env, log) -> UpdateReport:
    current_text = report.current or target.current
    current = version_tuple(current_text)
    candidate = version_tuple(release.tag)
    if current is None:
        raise ValueError(f"无法确认 MaaEnd 本机版本 {current_text or '未知'}")
    if current >= candidate:
        return UpdateReport(current_text, release.tag, False, False)
    if action == "check":
        return UpdateReport(current_text, release.tag, True, False)
    ids = {target.script_id}
    ensure_profiles_idle(port, ids)
    if release.tag not in stages:
        stages[release.tag] = prepare_maaend_release(
            release, tools_root, lambda url, path: curl(url, env, destination=path), log,
        )
    ensure_profiles_idle(port, ids)
    project = preview_mfw_project(port, target.script_id) or {}
    ready = version_tuple(str(project.get("version") or ""))
    if ready == candidate:
        return UpdateReport(release.tag, release.tag, False, True)
    if ready != current:
        raise ValueError("MaaEnd 托管版本在下载期间发生变化，请重新运行开始更新")
    sync_source(port, target.script_id, stages[release.tag])
    project = preview_mfw_project(port, target.script_id) or {}
    installed = str(project.get("version") or "")
    if version_tuple(installed) != candidate:
        raise ValueError(f"MaaEnd 导入后版本核对失败（目标 {release.tag}，托管当前 {installed or '未知'}）")
    update_shortcuts(tools_root, target.source, stages[release.tag], log)
    return UpdateReport(installed, release.tag, False, True)


def resume_updated_hub(port, tools_root, hub_root, config, log):
    # The parent keeps the maintenance lock and redacts the child's log.
    log("Hub 已更新，重新加载维护程序和兼容性检查")
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", "-u", "-m", "core.maintenance"], cwd=hub_root,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
    ) as child:
        child.stdin.write(json.dumps([port, str(tools_root), config]))
        child.stdin.close()
        for line in child.stdout:
            log(line.rstrip())
        return child.wait() == 0


def operate(action: str, port: int, tools_root: Path, hub_root: Path, config: dict, log, *, pulled=False) -> bool:
    targets = discover(port, tools_root)
    if action == "apply":
        targets = [*targets, *comparison_targets()]
    if not targets:
        log("当前没有发现支持检查的 AUTO-MAS 托管")
        return action == "check"
    proxy = config.get("proxy", "")
    env = proxy_env(proxy or default_proxy(port))
    hub_profiles = {target.script_id for target in targets if target.mode == "hub"}
    maa_profiles = [target for target in targets if target.mode == "maabbb"]
    api_limited = False

    def github_api(path: str) -> dict:
        nonlocal api_limited
        if api_limited:
            raise ValueError("本轮 GitHub REST API 已限流")
        url = f"https://api.github.com/{path}"
        try:
            data = json.loads(curl(url, env))
        except UpdateHttpError as exc:
            if exc.rate_limited:
                api_limited = True
            raise
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"GitHub REST API 未返回有效 JSON · {url}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"GitHub REST API 返回的元数据格式异常 · {url}")
        return data

    def can_use_public_metadata(exc: ValueError) -> bool:
        return api_limited or (
            isinstance(exc, UpdateHttpError) and exc.connect < 400
            and exc.status in (403, 404, 429, 500, 502, 503, 504)
        )

    @cache
    def public_release(game: str) -> dict:
        return public_latest_release(REPOSITORIES[game], _PUBLIC_RELEASE_ASSETS[game], lambda url: curl(url, env),
                                     lambda url: curl(url, env, head=True))

    @cache
    def remote(game: str) -> dict:
        path = "commits/HEAD" if game in REVISION_PROJECTS else "releases/latest"
        repo = REPOSITORIES[game]
        try:
            return github_api(f"repos/{repo}/{path}")
        except ValueError as exc:
            if not can_use_public_metadata(exc):
                raise
            if game in REVISION_PROJECTS:
                log(f"{repo} · 改用 Git 查询上游提交 · {exc}")
                return {"sha": github_commit(repo, "HEAD", env)}
            if game in _PUBLIC_RELEASE_ASSETS and game != "endfield":
                log(f"{repo} · 改用 GitHub 官方发布页读取版本、下载地址和 SHA-256 · {exc}")
                return public_release(game)
            log(f"{repo} · 改用 GitHub 官方发布页读取版本 · {exc}")
            return {"tag_name": public_latest_tag(repo, lambda url: curl(url, env, head=True))}

    @cache
    def maa_tag_source(tag: str) -> bytes:
        path = MAA_BBB_PATCH_FILE.as_posix()
        try:
            return curl(f"https://raw.githubusercontent.com/{REPOSITORIES['honkai3']}/{tag}/{path}", env)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ValueError(f"无法读取 Maa_bbb 官方标签 {tag} 中的 {path}：{exc}") from exc

    if action == "apply":
        choices = set(config.get("selected", []))
        if not choices:
            log("请先通过「通用配置」勾选要更新的项目")
            return False
        matched = {target.id for target in targets if target.selectable}
        if choices - matched:
            log("所选托管有变更，请通过「通用配置」重新保存项目选择")
            return False
        targets = [target for target in targets if target.id in choices]

    @cache
    def dotabyss_version():
        source = hub_root / "integrations" / "dotabyss-automas"
        if not hub_commit or git_value(hub_root, "rev-parse", "HEAD") == hub_commit:
            return hub_source_version("dotabyss", source)
        url = f"https://raw.githubusercontent.com/{HUB_REPO}/{hub_commit}/integrations/dotabyss-automas/interface.json"
        return str(json.loads(curl(url, env)).get("version") or "")

    hub_commit = ""
    failures = 0
    if action == "check" and any(target.mode == "hub" for target in targets):
        try:
            current = git_value(hub_root, "rev-parse", "HEAD")
            try:
                latest = github_api(f"repos/{HUB_REPO}/commits/main")["sha"]
            except ValueError as exc:
                if not can_use_public_metadata(exc):
                    raise
                log(f"{HUB_REPO} · 改用 Git 查询 main 分支 · {exc}")
                latest = github_commit(HUB_REPO, "refs/heads/main", env)
            hub_commit = latest
            log(f"Daily Clear Hub · 本机 {current[:12] or '未知'} → origin/main {latest[:12]} · "
                f"{version_state(current, latest, revision=True)}")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            failures += 1
            log(f"Daily Clear Hub · 未能检查更新：{exc}")
    hub_ready = pulled
    if action == "apply" and not pulled and any(t.mode in {"hub", "compare"} for t in targets):
        try:
            ensure_profiles_idle(port, hub_profiles)
            changed = pull_hub(hub_root, env, log)
        except _ApiUnavailable:
            raise
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            log(f"Hub 更新失败 · {exc}")
        else:
            if changed is True:
                return resume_updated_hub(port, tools_root, hub_root, config, log)
            hub_ready = True
    if pulled:
        ensure_profiles_idle(port, hub_profiles)
    processed_hub_games = set()
    maa_stages = {}
    maaend_stages = {}
    for target in targets:
        try:
            if target.mode == "maabbb":
                release = maabbb_release(remote("honkai3"))
                siblings = [item for item in maa_profiles if target.import_channel
                            and item.script_id != target.script_id and not item.follow
                            and item.import_channel == target.import_channel]
                maintain_maabbb(action, port, tools_root, target, release,
                                lambda: maa_tag_source(release.tag), maa_stages, env, log, siblings)
            elif target.mode in {"mfw", "hsr"}:
                if action == "apply" and proxy:
                    set_update_proxy(port, target, proxy)
                report, fallback = native_update(action, port, target, log)
                if fallback:
                    log(f"{target.label} · {fallback}，改用官方发布页")
                    if target.engine == "M7A":
                        report = maintain_m7a(
                            target.source, public_release("starrail"), action == "apply",
                            lambda url, path: curl(url, env, destination=path),
                            lambda: ensure_profiles_idle(port, {target.script_id}), log,
                        )
                    else:
                        report = maintain_maaend_public(action, port, tools_root, target, report,
                                                       maaend_release(public_release("endfield")), maaend_stages, env, log)
                state = report.reason or ("已更新" if report.updated else "有新版" if report.available else "当前版本已是最新")
                log(f"{target.label} · 本机 {report.current or '未知'} → 上游 {report.latest or '未知'} · {state}")
                if (report.reason and not report.latest) or (action == "apply" and report.available and not report.updated):
                    failures += 1
            elif action == "apply" and target.mode in {"hub", "compare"}:
                if target.game in processed_hub_games:
                    continue
                processed_hub_games.add(target.game)
                if not hub_ready:
                    raise ValueError("Hub 拉取未完成，已跳过安装")
                profiles = [item for item in targets if item.game == target.game and item.mode == target.mode]
                if target.mode == "compare":
                    apply_comparisons(hub_root, tools_root, port, profiles, env, log)
                else:
                    upstream = None
                    if target.game in LOCAL_PROJECTS and target.game in REPOSITORIES:
                        metadata = remote(target.game)
                        if target.game in REVISION_PROJECTS:
                            sha = metadata.get("sha")
                            if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
                                raise ValueError("上游未返回有效提交")
                            upstream = sha, ""
                        else:
                            tag = metadata.get("tag_name")
                            name = _HUB_ASSETS[target.game](tag)
                            release = official_zip_release(metadata, target.game, REPOSITORIES[target.game], name=name)
                            latest_version = version_tuple(release.tag)
                            if any((current := version_tuple(item.current)) and current > latest_version
                                   for item in profiles):
                                log(f"{target.label} · 本机版本高于上游 {tag}，跳过降级")
                                continue
                            upstream = release.tag, release.digest
                    installed = apply_hub(hub_root, tools_root, port, profiles, env, log, upstream)
                    if upstream:
                        log(f"{target.label} · 已核对上游版本 {installed[:12]}")
            elif action == "apply" and target.mode == "bettergi":
                ensure_profiles_idle(port, {target.script_id})
                installed = update_bettergi(target.source, remote(target.game), lambda url, path: curl(url, env, destination=path), log)
                log(f"{target.label} · 当前版本 {installed}")
            elif target.game == "dotabyss":
                version = dotabyss_version()
                if not version:
                    raise ValueError("找不到 Hub 点渊版本")
                channel = "Hub main" if hub_commit else "本地 Hub"
                log(f"{target.label} · 本机 {target.current or '未知'} → {channel} {version} · "
                    f"{version_state(target.current, version)} · {target.view()['mode']}")
            else:
                revision = target.game in REVISION_PROJECTS
                latest = str(remote(target.game).get("sha" if revision else "tag_name") or "")
                current = bettergi_version(target.source) if target.mode == "bettergi" else target.current
                state = version_state(current, latest, revision=revision)
                log(f"{target.label} · 本机 {(current[:12] if revision else current) or '未知'} → "
                    f"上游 {(latest[:12] if revision else latest) or '未知'} · {state} · {MODE_TEXT[target.mode]}")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            failures += 1
            log(f"{target.label} · {exc}")
            if action == "apply" and isinstance(exc, _ApiUnavailable):
                log("无法确认当前后台更新是否已结束，已暂停本次剩余更新")
                break

    log(f"本轮{MAINT_NAMES[action]}结束，{failures} 项无法完成")
    return failures == 0


if __name__ == "__main__":
    port, tools, settings = json.load(sys.stdin)
    sys.exit(0 if operate("apply", port, Path(tools), Path.cwd(), settings, print, pulled=True) else 1)

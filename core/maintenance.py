"""Discover and update the automation projects used by local AUTO-MAS profiles."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

from core.automas_backend import (
    _ApiUnavailable, _MAA_PROJECTS, _check_health, _check_success, _request, _uuid, is_nkas_profile,
)
from core.maintenance_bettergi import apply_update as update_bettergi, read_version as bettergi_version
from core.maintenance_mas import hsr_update, mfw_update, source_status, sync_source
from core.pcr_setup import PCR_SOURCE_REVISION


HUB_REPO = "electrovalentbond/daily-clear-hub"
REPOSITORIES = {
    "honkai3": "miaojiuqing/Maa_bbb",
    "pcr": "Gibberer/pcr-script",
    "bhxy2": "freeze-12/MaaBH2",
    "endfield": "MaaEnd/MaaEnd",
    "nikke": "megumiss/NIKKEAutoScript",
    "gakumas": "SuperWaterGod/MaaGakumasu",
    "dotabyss": "Azure-Sora/MaaDotAbyss",
    "genshin": "babalae/better-genshin-impact",
    "zzz": "OneDragon-Anything/ZenlessZoneZero-OneDragon",
}
LOCAL_PROJECTS = {"pcr", "bhxy2", "nikke", "gakumas", "dotabyss"}
DOTABYSS_INITIAL_REVISION = "8ec90d7b900b9feaaac35cd78498e928e2e2a067"
REVISION_PROJECTS = {"pcr", "zzz", "dotabyss"}
MODE_TEXT = {
    "mfw": "AUTO-MAS 项目更新",
    "hsr": "AUTO-MAS 星铁程序更新",
    "bettergi": "BetterGI 正式版安装程序",
    "hub": "更新 Hub 并应用已适配的版本",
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

    @property
    def id(self) -> str:
        return f"{self.game}:{self.script_id}" + (f":{self.engine}" if self.engine else "")

    @property
    def selectable(self) -> bool:
        return self.mode in {"mfw", "hsr", "bettergi", "hub"}

    def view(self) -> dict:
        return {"id": self.id, "label": self.label, "mode": MODE_TEXT[self.mode], "selectable": self.selectable}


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


def mfw_target(port: int, uid: str, profile: dict, label: str, tools_root: Path) -> Target | None:
    reply = _request(port, "/api/scripts/maafw/preview", {"scriptId": uid}, timeout=12)
    project = (reply.get("data") or {}).get("project")
    if reply.get("code") != 200 or not isinstance(project, dict):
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
    follow = bool((profile.get("Embedded") or {}).get("FollowSource") or (status or {}).get("sourceForm"))
    mode = "hub" if game in LOCAL_PROJECTS and hub_source(game, source, tools_root) else "mfw"
    if status is None or (mode == "mfw" and follow):
        mode = "source"
    if mode == "mfw" and not (project.get("github") or project.get("mirrorchyanRid")):
        mode = "source"
    current = str(project.get("version") or "")
    if game in {"pcr", "dotabyss"}:
        adapter = read_json(source / "local.json") if source else {}
        backing = absolute_path(adapter.get(f"{game}_root"))
        current = str(adapter.get(f"{game}_revision") or "")
        if backing is not None and (backing / ".git").exists():
            current = git_value(backing, "rev-parse", "HEAD")
        elif backing is not None and mode == "hub" and not current:
            legacy_root = "pcr-script" if game == "pcr" else "MaaDotAbyss-v0.2.0"
            if legacy_root in backing.parts:
                current = PCR_SOURCE_REVISION if game == "pcr" else DOTABYSS_INITIAL_REVISION
    return Target(game, uid, label, mode, current, source, follow, str(name).startswith("DailyClearHubUu"))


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
                    targets.append(Target("starrail", uid, f"{label} · {name}", "hsr", source=source, engine=engine))
        elif kind == "BetterGIConfig" and root:
            targets.append(Target("genshin", uid, label, "bettergi", source=root))
        elif kind == "ZzzOdConfig" and root:
            targets.append(Target("zzz", uid, label, "zzz", git_value(root, "rev-parse", "HEAD"), root))
        elif kind == "MaaEndConfig" and (root := root or absolute_path(info.get("Path"))):
            targets.append(Target("endfield", uid, label, "maaend", str(read_json(root / "interface.json").get("version") or ""), root))
        elif kind == "GeneralConfig" and root and is_nkas_profile(profile):
            installed = absolute_path(read_json(root / "local.json").get("nkas_root"))
            current = installed.name.removeprefix("NKAS-") if installed else ""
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


def curl(url: str, env: dict, *, destination: Path | None = None) -> bytes:
    arguments = ["curl.exe", "--fail", "--silent", "--show-error", "--location", "--connect-timeout", "12", "--retry", "2"]
    if destination is None:
        arguments += ["--max-time", "30", "--max-filesize", "4194304", "--header", "Accept: application/vnd.github+json"]
    else:
        arguments += ["--max-time", "1800", "--output", str(destination)]
    reply = subprocess.run([*arguments, url], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=2000 if destination else 95)
    if reply.returncode:
        raise ValueError(f"网络请求失败（curl {reply.returncode}），请检查代理和 GitHub 连接")
    return reply.stdout


def git_value(root: Path, *command: str) -> str:
    try:
        reply = subprocess.run(["git.exe", "-C", str(root), *command], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return reply.stdout.strip() if reply.returncode == 0 else ""


def pull_hub(root: Path, env: dict, log) -> None:
    origin = git_value(root, "remote", "get-url", "origin").casefold().removesuffix(".git")
    if origin not in {f"https://github.com/{HUB_REPO}", f"git@github.com:{HUB_REPO}", f"ssh://git@github.com/{HUB_REPO}"}:
        raise ValueError("Hub 的 origin 需要指向官方仓库，以便应用 Hub 已适配的更新")
    if git_value(root, "branch", "--show-current") != "main":
        raise ValueError("请使用 Hub 的 main 分支应用已适配的更新")
    log("正在拉取 Daily Clear Hub 的 main 分支")
    reply = subprocess.run(["git.exe", "-C", str(root), "pull", "--ff-only", "origin", "main"],
                           stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=180)
    if reply.returncode:
        raise ValueError("Hub 无法快进更新，请检查 Git 的网络或本地改动")
    log(f"当前 Hub 提交 {git_value(root, 'rev-parse', '--short', 'HEAD')}")


def ensure_profiles_idle(port: int, script_ids: set[str]) -> None:
    tasks = _request(port, "/api/dispatch/runtime-snapshot").get("tasks")
    if not isinstance(tasks, list) or any(not isinstance(task, dict) for task in tasks):
        raise ValueError("AUTO-MAS 未返回运行中任务，无法确认更新文件是否空闲")
    if any(task.get("scriptId") in script_ids for task in tasks):
        raise ValueError("目标托管正在运行，等它结束后重试更新")


def apply_hub(root: Path, tools_root: Path, port: int, targets: list[Target], env: dict, log) -> None:
    game = targets[0].game
    ensure_profiles_idle(port, {item.script_id for item in targets})
    with TemporaryDirectory(prefix="dch-maintenance-") as temporary:
        result = Path(temporary) / "result.json"
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(root / "scripts" / "setup-windows.ps1"), "-Games", game,
                   "-ToolsRoot", str(tools_root), "-AutoMasPort", str(port), "-ResultFile", str(result)]
        if any(item.with_uu for item in targets):
            command += ["-WithUu"]
        log(f"正在安装 Hub 已适配的版本和资源（{game}）")
        process = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
        if process.returncode:
            raise ValueError(f"Hub 安装步骤失败（PowerShell {process.returncode}），可用同一仓库的安装命令检查具体原因")
        if game == "nikke":
            log("已刷新 NKAS 本机适配器和托管配置")
            return
        install = read_json(result).get(game, {})
        for target in targets:
            source = absolute_path(install.get("uu" if target.with_uu else "source"))
            if not under(source, tools_root) or not (source / "interface.json").is_file():
                raise ValueError("安装完成，但未找到本轮安装的 MFW 来源目录")
            current = target.source
            same = current is not None and current.resolve() == source.resolve()
            sync_source(port, target.script_id, None if same and target.follow else source)
            log(f"{target.label} · 已同步 Hub 安装的版本和资源")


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


def operate(action: str, port: int, tools_root: Path, hub_root: Path, config: dict, log) -> bool:
    targets = discover(port, tools_root)
    if not targets:
        log("当前没有发现支持检查的 AUTO-MAS 托管")
        return action == "check"
    proxy = config.get("proxy", "")
    env = proxy_env(proxy or default_proxy(port))
    hub_profiles = {target.script_id for target in targets if target.mode == "hub"}

    @cache
    def remote(game: str) -> dict:
        path = "commits/HEAD" if game in REVISION_PROJECTS else "releases/latest"
        return json.loads(curl(f"https://api.github.com/repos/{REPOSITORIES[game]}/{path}", env))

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

    failures = 0
    if action == "check" and any(target.mode == "hub" for target in targets):
        try:
            current = git_value(hub_root, "rev-parse", "HEAD")
            latest = json.loads(curl(f"https://api.github.com/repos/{HUB_REPO}/commits/main", env))["sha"]
            log(f"Daily Clear Hub · 本机 {current[:12] or '未知'} → origin/main {latest[:12]} · "
                f"{version_state(current, latest, revision=True)}")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            failures += 1
            log(f"Daily Clear Hub · 未能检查更新：{exc}")
    hub_attempted = False
    hub_ready = False
    processed_hub_games = set()
    for target in targets:
        try:
            if target.mode in {"mfw", "hsr"}:
                if action == "apply" and proxy:
                    set_update_proxy(port, target, proxy)
                report = (mfw_update(port, target.script_id, action == "apply", log) if target.mode == "mfw"
                          else hsr_update(port, target.script_id, target.engine, action == "apply", log))
                state = report.reason or ("已更新" if report.updated else "有新版" if report.available else "当前版本已是最新")
                log(f"{target.label} · 本机 {report.current or '未知'} → 上游 {report.latest or '未知'} · {state}")
                if (report.reason and not report.latest) or (action == "apply" and report.available and not report.updated):
                    failures += 1
            elif action == "apply" and target.mode == "hub":
                if target.game in processed_hub_games:
                    continue
                processed_hub_games.add(target.game)
                if not hub_attempted:
                    hub_attempted = True
                    ensure_profiles_idle(port, hub_profiles)
                    pull_hub(hub_root, env, log)
                    hub_ready = True
                if not hub_ready:
                    raise ValueError("Hub 拉取未完成，已跳过安装")
                apply_hub(hub_root, tools_root, port, [item for item in targets if item.game == target.game and item.mode == "hub"], env, log)
            elif action == "apply" and target.mode == "bettergi":
                ensure_profiles_idle(port, {target.script_id})
                installed = update_bettergi(target.source, remote(target.game), lambda url, path: curl(url, env, destination=path), log)
                log(f"{target.label} · 当前版本 {installed}")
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

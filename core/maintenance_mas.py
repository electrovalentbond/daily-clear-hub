from __future__ import annotations

import re
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from threading import Thread

from core.automas_backend import _ApiUnavailable, _request, _uuid, _validate_port


_MFW_UPDATE = "/api/scripts/maafw/update"
_MFW_JOB = f"{_MFW_UPDATE}/job"
_MFW_EMBEDDED = "/api/scripts/maafw/embedded"
_HSR_UPDATE = "/api/scripts/hsr/update"
_CHECK_TIMEOUT = 180
_INSTALL_TIMEOUT = 3600
_SYNC_TIMEOUT = 600
_POLL_INTERVAL = 2
_PROGRESS_STAGES = {
    "checking": "检查项目版本",
    "downloading": "下载更新包",
    "extracting": "解压更新包",
    "applying": "应用项目更新",
    "post_validating": "检查新版本的运行环境",
    "rolled_back": "回滚项目更新",
}
_CDK_ERRORS = {
    "absent": "未配置此托管的 Mirror 酱 CDK",
    "expired": "Mirror 酱 CDK 已过期",
    "invalid": "Mirror 酱 CDK 无效",
    "quota": "Mirror 酱下载额度已用完",
    "mismatched": "Mirror 酱 CDK 与项目不匹配",
    "blocked": "Mirror 酱 CDK 无法使用",
}
_FOLLOW_SOURCE = "托管跟随来源目录，请更新来源目录后同步"
_UPDATE_UNCERTAIN = "无法确认 AUTO-MAS 更新结果，请查看托管的更新进度后再决定是否重试"
_URL = re.compile(r"(?i)\b(?:https?|socks[45]h?)://[^\s\"'<>]+")
_SECRET = re.compile(r"(?i)(\bbearer\s+|\b(?:cdk|token|password|proxy-authorization)\s*[:=]\s*)[^\s,;]+")


@dataclass(frozen=True)
class UpdateReport:
    """A discovered update can be available but blocked, in which case reason is set."""

    current: str
    latest: str
    available: bool
    updated: bool
    reason: str = ""


def _message(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = _URL.sub("[地址已隐藏]", value)
    text = _SECRET.sub(r"\1[已隐藏]", text)
    return " ".join(text.split())[:300]


def _reply_data(reply: dict, action: str) -> dict:
    code = reply.get("code")
    if type(code) is not int:
        raise ValueError(f"AUTO-MAS {action}返回了无法识别的状态")
    if code != 200 or reply.get("status") != "success":
        reason = _message(reply.get("message")) or f"状态码 {code}"
        raise ValueError(f"AUTO-MAS {action}：{reason}")
    data = reply.get("data")
    if not isinstance(data, dict):
        raise ValueError(f"AUTO-MAS {action}返回了无法识别的数据")
    return data


def _update_report(reply: dict, *, mfw: bool, apply: bool) -> UpdateReport:
    if mfw and reply.get("code") == 400:
        message = _message(reply.get("message"))
        if "不做项目更新" in message and ("跟随来源目录" in message or "源码形态" in message):
            return UpdateReport("", "", False, False, _FOLLOW_SOURCE)

    data = _reply_data(reply, "更新项目" if apply else "检查项目更新")
    if mfw:
        current, latest, available = "currentVersion", "latestVersion", "updateAvailable"
    else:
        current, latest, available = "current_version", "latest_version", "update_available"
    if any(type(data.get(key)) is not bool for key in ("checked", "updated", available, "installable")):
        raise ValueError("AUTO-MAS 返回了无法识别的项目更新结果")
    if any(data.get(key) is not None and not isinstance(data[key], str) for key in (current, latest)):
        raise ValueError("AUTO-MAS 返回了无法识别的项目版本")

    reason = ""
    if not data["updated"] and (not data["checked"] or (data[available] and (apply or not data["installable"]))):
        cdk = data.get("cdkStatus")
        cdk_reason = _CDK_ERRORS.get(cdk, "") if isinstance(cdk, str) else ""
        summary = _message(reply.get("message"))
        reason = (
            (cdk_reason if cdk != "absent" else "")
            or _message(data.get("skippedReason"))
            or _message(data.get("message"))
            or (summary if summary != "操作成功" else "")
            or (cdk_reason if data[available] and not data["installable"] else "")
            or ("当前更新源没有可安装的版本" if data[available] else "未完成版本检查")
        )
    return UpdateReport(
        _message(data.get(current)), _message(data.get(latest)), data[available], data["updated"], reason,
    )


def _job_snapshot(port: int, script_id: str) -> dict:
    reply = _request(port, _MFW_JOB, {"scriptId": script_id, "wait": False})
    data = _reply_data(reply, "查询 MFW 更新进度")
    state = data.get("state")
    if state not in ("idle", "running", "finished") or (
        state != "idle" and (not isinstance(data.get("jobId"), str) or not data["jobId"])
    ):
        raise ValueError("AUTO-MAS 返回了无法识别的 MFW 更新进度")
    return data


def _progress(job: dict) -> tuple[str, int | None] | None:
    events = job.get("events")
    if not isinstance(events, list):
        return None
    for event in reversed(events):
        if not isinstance(event, dict):
            continue
        stage = event.get("stage")
        if not isinstance(stage, str) or stage not in _PROGRESS_STAGES:
            continue
        percent = event.get("percent")
        return _PROGRESS_STAGES[stage], (
            int(percent) if type(percent) in (float, int) and 0 <= percent <= 100 else None
        )
    return None


def _apply_mfw(port: int, script_id: str, log: Callable[[str], None]) -> dict:
    # AUTO-MAS waits for the background job in the apply request. Keep that request
    # open while reading snapshots, and only use a snapshot result if the request fails.
    baseline = _job_snapshot(port, script_id)
    previous_job = baseline.get("jobId") if baseline["state"] == "finished" else None
    active_job = baseline.get("jobId") if baseline["state"] == "running" else None
    future: Future[dict] = Future()

    def submit() -> None:
        try:
            reply = _request(port, _MFW_UPDATE, {"scriptId": script_id, "action": "apply"}, timeout=_INSTALL_TIMEOUT)
        except Exception as exc:
            future.set_exception(exc)
        else:
            future.set_result(reply)

    Thread(target=submit, name="automas-mfw-update", daemon=True).start()
    deadline = time.monotonic() + _INSTALL_TIMEOUT
    request_error: ValueError | None = None
    last_progress: tuple[str, int | None] | None = None
    while (remaining := deadline - time.monotonic()) > 0:
        if request_error is None:
            try:
                return future.result(timeout=min(_POLL_INTERVAL, remaining))
            except TimeoutError:
                pass
            except ValueError as exc:
                request_error = exc
        try:
            job = _job_snapshot(port, script_id)
        except ValueError:
            if request_error is not None:
                break
            continue

        job_id = job.get("jobId")
        if job["state"] == "idle" or job_id == previous_job or (active_job and job_id != active_job):
            if request_error is not None:
                break
            continue
        active_job = job_id
        progress = _progress(job)
        if progress is not None and progress != last_progress:
            stage, percent = progress
            log(f"AUTO-MAS {stage}" + (f" {percent}%" if percent is not None else ""))
            last_progress = progress
        if request_error is not None:
            if job["state"] == "finished":
                result = job.get("result")
                if isinstance(result, dict):
                    return {**result, "status": "success" if result.get("code") == 200 else "error"}
                break
            time.sleep(min(_POLL_INTERVAL, remaining))
    raise _ApiUnavailable(_UPDATE_UNCERTAIN) from request_error


def mfw_update(port: int, script_id: str, apply: bool, log: Callable[[str], None]) -> UpdateReport:
    port, script_id = _validate_port(port), _uuid(script_id, "script_id")
    if apply:
        reply = _apply_mfw(port, script_id, log)
    else:
        reply = _request(port, _MFW_UPDATE, {"scriptId": script_id, "action": "check"}, timeout=_CHECK_TIMEOUT)
    return _update_report(reply, mfw=True, apply=apply)


def hsr_update(port: int, script_id: str, engine: str, apply: bool, log: Callable[[str], None]) -> UpdateReport:
    port, script_id = _validate_port(port), _uuid(script_id, "script_id")
    if engine not in ("M7A", "SRA"):
        raise ValueError("星铁托管的更新引擎应为 M7A 或 SRA")
    action = "apply" if apply else "check"
    if apply:
        log(f"AUTO-MAS 正在更新 {engine}")
    try:
        reply = _request(
            port, _HSR_UPDATE, {"scriptId": script_id, "engine": engine, "action": action},
            timeout=_INSTALL_TIMEOUT if apply else _CHECK_TIMEOUT,
        )
    except _ApiUnavailable as exc:
        if apply:
            raise _ApiUnavailable(_UPDATE_UNCERTAIN) from exc
        raise
    return _update_report(reply, mfw=False, apply=apply)


def source_status(port: int, script_id: str) -> dict:
    port, script_id = _validate_port(port), _uuid(script_id, "script_id")
    reply = _request(port, f"{_MFW_EMBEDDED}/status", {"scriptId": script_id})
    return _reply_data(reply, "查询 MFW 来源目录")


def sync_source(port: int, script_id: str, source_path: Path | None = None) -> None:
    port, script_id = _validate_port(port), _uuid(script_id, "script_id")
    payload = {"scriptId": script_id}
    endpoint = "sync"
    if source_path is not None:
        endpoint = "reimport"
        payload["sourcePath"] = str(source_path)
    reply = _request(port, f"{_MFW_EMBEDDED}/{endpoint}", payload, timeout=_SYNC_TIMEOUT)
    _reply_data(reply, "同步 MFW 来源目录")

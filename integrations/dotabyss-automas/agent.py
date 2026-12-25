from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction


INSTALL_CONFIG = Path(__file__).with_name("local.json")
JOB = Path(__file__).with_name("job.py")
STARTUP_TASK = "prepare_home"
SHUTDOWN_TASK = "shutdown"
SESSION_COOLDOWN_SECONDS = 60
WINDOW_CLOSE_SECONDS = 10
# AUTO-MAS starts a fresh Agent per run attempt. Keep the skip within that attempt.
_maintenance_skip_active = False
BATTLE_TASKS = {
    "adventure_forces": "势力任务",
    "adventure_intercept": "迎击战",
    "expedition": "探索任务",
    "mirror_corridor": "活动清体力",
    "main_story": "主线清体力",
}
LOCAL_TASKS = {
    STARTUP_TASK: "清理启动弹窗",
    "claim_idle_reward": "领取挂机奖励",
    "claim_gifts_new": "领取礼物",
    "character_gifts": "领取角色礼物",
    "daily_pack": "领取每日免费礼包",
    "claim_missions": "领取任务奖励",
    SHUTDOWN_TASK: "关闭游戏",
    **BATTLE_TASKS,
}
CONTINUE_AFTER_DEFEAT = {"adventure_forces", "adventure_intercept"}
TASKS = set(LOCAL_TASKS)
TASK_STATUS = {
    "done": "执行完成",
    "skipped": "跳过",
    "blocked": "游戏阻止了任务，请检查窗口内的提示和连接状态",
    "defeat": "战斗失败",
    "failed": "未完成，请检查当前游戏画面",
    "incomplete": "达到执行上限，任务未完成",
    "partial": "部分完成，请查看仍未完成的游戏项目",
    "wrong_scene": "游戏不在预期界面，请回到游戏主页后重试",
    "error": "执行异常，请检查游戏与本机安装",
    "setup": "本机依赖未就绪，请重新运行 setup-windows.ps1 -Games dotabyss",
    "window": "无法连接已选的 DMM 游戏窗口，请打开游戏并保持在桌面上",
    "resolution": "未能自动恢复至 1280×720，请检查游戏窗口",
    "session_expired": "游戏显示错误代码 403",
    "maintenance": "游戏更新维护中",
}


def installed_paths() -> tuple[Path, Path]:
    try:
        installation = json.loads(INSTALL_CONFIG.read_text(encoding="utf-8-sig"))
        hub = Path(installation["hub_root"])
        upstream = Path(installation["dotabyss_root"])
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise ValueError("无法读取本机安装路径，请重新安装 Dot Abyss 接入并同步来源") from exc
    if not (
        hub.is_absolute() and (hub / "core" / "scheduler.py").is_file()
        and upstream.is_absolute() and (upstream / "dotabyss_agent" / "device.py").is_file()
        and (upstream / ".venv" / "Scripts" / "python.exe").is_file()
    ):
        raise ValueError("找不到 Hub、MaaDotAbyss 源码或其 Python 环境，请重新安装并同步来源")
    return hub, upstream


def execute_task(context, task: str) -> str:
    hub, upstream = installed_paths()
    tasker = context.tasker
    info = tasker.controller.info
    hwnd = info.get("hwnd")
    if info.get("type") != "win32" or type(hwnd) is not int or hwnd <= 0:
        raise ValueError("AUTO-MAS 没有提供已绑定的 DMM 游戏窗口")

    sys.path.insert(0, str(hub))
    try:
        from core.scheduler import run_command
    finally:
        sys.path.pop(0)

    python = upstream / ".venv" / "Scripts" / "python.exe"
    timeout = 1200 if task in BATTLE_TASKS else 720
    if task == STARTUP_TASK:
        timeout = 150
    elif task == SHUTDOWN_TASK:
        timeout = 30
    with TemporaryDirectory(prefix="daily-clear-dotabyss-") as directory:
        result_path = Path(directory) / "result.json"
        command = [str(python), "-I", "-B", "-X", "utf8", str(JOB), task, str(hwnd), str(result_path)]
        # Read the local job's structured result instead of its native framework output.
        code = run_command(
            command, upstream, timeout,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cancelled=lambda: tasker.stopping,
        )
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Dot Abyss 没有返回任务结果（退出码 {code}）") from exc
    if not isinstance(result, dict) or result.get("task") != task:
        raise ValueError("Dot Abyss 返回的任务结果与当前任务不符")
    status = result.get("status")
    if not isinstance(status, str) or status not in TASK_STATUS:
        raise ValueError("Dot Abyss 返回未知的任务状态")
    if code != 0 and status in {"done", "skipped", "defeat", "maintenance"}:
        raise ValueError(f"Dot Abyss 未正常退出（退出码 {code}）")
    detail = result.get("detail")
    if isinstance(detail, str) and detail:
        print(f"{LOCAL_TASKS.get(task, task)}：{detail[:400]}", flush=True)
    return status


def fail_task(context, task):
    if task == STARTUP_TASK and not context.tasker.stopping:
        print("[ERROR] 未确认进入主城，停止本轮 Dot Abyss 日常", flush=True)
        # Post the stop without waiting inside the action it needs to stop.
        context.tasker.post_stop()
    return False


def close_bound_game(tasker):
    if tasker.stopping:
        return False
    controller = tasker.controller
    if not controller.connected:
        return True
    job = controller.post_stop_app("")
    deadline = monotonic() + WINDOW_CLOSE_SECONDS
    while not tasker.stopping:
        # StopApp starts an asynchronous Win32 process exit. AUTO-MAS reruns the
        # launch pretask only once the old game window actually disappears.
        if not controller.connected:
            return True
        if job.job_id <= 0 or job.failed or monotonic() >= deadline:
            break
        sleep(0.25)
    return False


def recover_session(context):
    tasker = context.tasker
    print(f"[ERROR] 像素深渊出现 403，暂停操作 {SESSION_COOLDOWN_SECONDS} 秒后重新启动游戏", flush=True)
    deadline = monotonic() + SESSION_COOLDOWN_SECONDS
    while not tasker.stopping:
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        sleep(min(1, remaining))
    if tasker.stopping:
        return False

    try:
        closed = close_bound_game(tasker)
    except (OSError, RuntimeError):
        closed = False
    if tasker.stopping:
        return False
    if closed:
        print("已关闭出现 403 的游戏，交由 AUTO-MAS 重试并重新启动", flush=True)
    else:
        print("[ERROR] 无法关闭出现 403 的游戏窗口，请关闭游戏后重新运行托管", flush=True)
    # The current action has to return before this tasker stop can finish.
    tasker.post_stop()
    return False


def _skip_for_maintenance(task):
    print(f"Dot Abyss 任务 {LOCAL_TASKS[task]}，因游戏更新维护跳过，按成功结束", flush=True)
    return True


@AgentServer.custom_action("DailyClearDotAbyss")
class DailyClearDotAbyss(CustomAction):
    def run(self, context, argv):
        global _maintenance_skip_active

        task = None
        try:
            payload = json.loads(getattr(argv, "custom_action_param", "") or "null")
            task = payload.get("task") if isinstance(payload, dict) else None
            if not isinstance(task, str) or task not in TASKS:
                raise ValueError("AUTO-MAS 的 Dot Abyss 任务参数无效")
            if _maintenance_skip_active:
                return _skip_for_maintenance(task)
            print(f"开始 Dot Abyss 任务 {LOCAL_TASKS.get(task, task)}", flush=True)
            status = execute_task(context, task)
            if status == "maintenance":
                _maintenance_skip_active = True
                print("检测到像素深渊维护页面，本项和其余任务因游戏更新维护按成功跳过", flush=True)
                return _skip_for_maintenance(task)
            if task == SHUTDOWN_TASK and status == "done" and not close_bound_game(context.tasker):
                print("[ERROR] 未能关闭 AUTO-MAS 绑定的像素深渊窗口", flush=True)
                return False
        except subprocess.TimeoutExpired:
            print("Dot Abyss 任务执行超时", flush=True)
            return fail_task(context, task)
        except ValueError as exc:
            print(f"Dot Abyss 任务失败，{exc}", flush=True)
            return fail_task(context, task)
        except (ImportError, OSError, RuntimeError):
            print("Dot Abyss 任务未能运行或已停止，请检查本机安装与调度状态", flush=True)
            return fail_task(context, task)
        if status == "session_expired":
            return recover_session(context)
        if status == "defeat" and task in CONTINUE_AFTER_DEFEAT:
            # A handled defeat is terminal. A failed Maa node can make AUTO-MAS retry the queue.
            print(f"[ERROR] {BATTLE_TASKS[task]}战斗失败，继续执行后续日常", flush=True)
            return True
        message = TASK_STATUS[status]
        if task == STARTUP_TASK and status == "done":
            message = "已进入主城"
        print(f"Dot Abyss 任务 {LOCAL_TASKS.get(task, task)}，{message}", flush=True)
        if status == "done" or (status == "skipped" and task != STARTUP_TASK):
            return True
        return fail_task(context, task)


if __name__ == "__main__":
    if len(sys.argv) < 2 or not AgentServer.start_up(sys.argv[-1]):
        raise SystemExit("Dot Abyss Agent 无法启动，请从 AUTO-MAS 运行托管")
    try:
        AgentServer.join()
    finally:
        AgentServer.shut_down()

"""Release a lingering LDPlayer COM server after AUTO-MAS closes the last VM."""

from __future__ import annotations

import argparse
import csv
import logging
import os
import subprocess
import sys
import time
from pathlib import Path


SERVICE = "ld9boxsvc.exe"
VM = "ld9boxheadless.exe"
CLIENTS = {VM, "dnplayer.exe", "ldplayer.exe", "ldconsole.exe", "dnconsole.exe", "vboxmanage.exe"}
CLSID = r"CLSID\{20191216-47b9-4a1e-82b2-07ccd5323c3f}\LocalServer32"


def registered_server():
    import winreg

    try:
        command = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, CLSID)
    except FileNotFoundError:
        return Path(os.environ["ProgramFiles"]) / "ldplayer9box" / SERVICE
    command = os.path.expandvars(command).strip()
    if command.startswith('"'):
        command = command.split('"', 2)[1]
    return Path(command)


def windows_names():
    # psutil can return an empty image name for Windows Secure System.
    # tasklist uses a separate system inventory; never assume a blank is safe.
    output = subprocess.check_output(
        [str(Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"), "/FO", "CSV", "/NH"],
        stdin=subprocess.DEVNULL, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return {int(row[1]): row[0] for row in csv.reader(output.decode("oem", errors="replace").splitlines())
            if len(row) >= 2 and row[1].isdecimal()}


def snapshot(ps):
    # Check all sessions and installations, including instances outside AUTO-MAS.
    clients = set()
    servers = []
    names = None
    ps.process_iter.cache_clear()
    for proc in ps.process_iter(["name"]):
        name = proc.info["name"]
        if not name:
            if names is None:
                names = windows_names()
            name = names.get(proc.pid)
            if not name:
                if not proc.is_running():
                    continue
                raise RuntimeError(f"无法核实系统进程 PID {proc.pid}")
        if name.casefold() in CLIENTS:
            clients.add((proc.pid, name.casefold()))
        elif name.casefold() == SERVICE:
            servers.append(proc)
    return clients, servers


def eligible(ps, servers):
    if len(servers) != 1:
        return None
    server = servers[0]
    path = Path(server.exe())
    if (path.name.casefold() != SERVICE or path != registered_server()
            or server.username() != ps.Process().username()):
        return None
    return server


def release_when_idle(ps, identity, *, sleep=time.sleep):
    # The account hook runs BEFORE AUTO-MAS closes the emulator. Never block
    # that hook, and never follow a new service or a newly started instance.
    idle = 0
    for _ in range(60):
        clients, servers = snapshot(ps)
        if len(servers) != 1 or (servers[0].pid, servers[0].create_time()) != identity:
            return "原雷电服务已退出或变化，无需处理"
        if clients:
            if idle:
                return "检测到雷电重新启动，取消清理"
        else:
            idle += 1
            if idle >= 7:
                server = eligible(ps, servers)
                if server is None or not server.is_running():
                    return "无法确认服务归属，跳过清理"
                clients, servers = snapshot(ps)
                if clients or servers != [server] or not server.is_running():
                    return "雷电状态已变化，取消清理"
                server.terminate()
                server.wait(timeout=10)
                return "已释放空闲的雷电 COM 服务，下次启动由雷电自动重建"
        sleep(1)
    return "仍有雷电实例或控制台运行，不处理共享服务"


def main():
    import psutil

    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--watch", nargs=2, metavar=("PID", "CREATED"))
    mode.add_argument("--recover", action="store_true", help="关闭全部雷电后检查空闲服务")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("仅支持 Windows")
    if args.watch:
        logs = Path(__file__).resolve().parents[1] / "logs"
        logs.mkdir(exist_ok=True)
        logging.basicConfig(filename=logs / "ldplayer-after.log",
                            encoding="utf-8", level=logging.INFO, format="%(asctime)s %(message)s")
        try:
            logging.info(release_when_idle(psutil, (int(args.watch[0]), float(args.watch[1]))))
        except (OSError, RuntimeError, subprocess.SubprocessError, psutil.Error):
            logging.exception("雷电退出检查失败")
        return
    clients, servers = snapshot(psutil)
    if args.recover and clients:
        print("雷电仍在运行，跳过空闲服务清理")
        return
    server = eligible(psutil, servers)
    if server is None:
        print("未发现可核实的雷电 COM 服务，无需处理")
        return
    identity = (server.pid, server.create_time())
    if args.recover:
        print(release_when_idle(psutil, identity))
        return
    # The emulator may already have exited by the time the account hook starts.
    subprocess.Popen(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--watch", *map(str, identity)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    print("已安排雷电退出检查，等待 AUTO-MAS 关闭实例")


if __name__ == "__main__":
    main()

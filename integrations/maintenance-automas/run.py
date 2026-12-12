"""Run a finite AUTO-MAS update check or apply the saved maintenance selection."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from config_ui import serve, validate_proxy


HUB_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HUB_ROOT))

from core.auto_setup import DEFAULT_TOOLS_ROOT
from core.automas_backend import DEFAULT_PORT, _validate_port
from core.maintenance import comparison_targets, discover, operate
from scripts.register_maintenance import CONFIG_FILENAME, DEFAULT_CONFIG, DONE, FAILED, STATE_DIRECTORY


_URL_CREDENTIALS = re.compile(r"(?i)\b((?:https?|socks5h?)://)[^/\s]+@")


def load_settings(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {"selected": [], "proxy": ""}
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("维护配置无法读取，请在 AUTO-MAS 中重新保存配置。") from exc
    selected = data.get("selected", DEFAULT_CONFIG["selected"]) if isinstance(data, dict) else None
    if not isinstance(selected, list) or any(not isinstance(item, str) or not item for item in selected):
        raise ValueError("维护配置里的项目列表无效，请在 AUTO-MAS 中重新保存配置。")
    if len(selected) != len(set(selected)):
        raise ValueError("维护配置里的项目重复，请在 AUTO-MAS 中重新保存配置。")
    return {"selected": selected, "proxy": validate_proxy(data.get("proxy", ""))}


def save_settings(path: Path, config: dict) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".maintenance-",
                                suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def run_lock(state: Path):
    import msvcrt

    with (state / ".run.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("另一个组件维护任务正在执行。请等它结束后重试。") from exc
        yield


def _redact(message: object, proxy: str = "") -> str:
    text = str(message)
    if proxy:
        text = text.replace(proxy, "[代理地址已隐藏]")
    return _URL_CREDENTIALS.sub(r"\1[凭据已隐藏]@", text)


def run_action(action: str, port: int, tools_root: Path, state: Path) -> int:
    log_root = state / "logs" / action
    log_root.mkdir(parents=True, exist_ok=True)
    started = datetime.now()
    path = log_root / f"run-{started:%Y%m%d-%H%M%S-%f}.log"
    proxy = ""
    with path.open("x", encoding="utf-8", buffering=1) as stream:
        def write(message: str) -> None:
            print(f"{datetime.now():%Y-%m-%d %H:%M:%S.%f} {message}", file=stream, flush=True)

        def log(message: str) -> None:
            for line in _redact(message, proxy).splitlines():
                if line:
                    write(f"维护 {line}")

        success = False
        try:
            with run_lock(state):
                config = load_settings(state / CONFIG_FILENAME)
                proxy = config["proxy"]
                success = operate(action, port, tools_root, HUB_ROOT, config, log) is True
        except (AttributeError, KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            log(f"任务失败。{exc}")
        except KeyboardInterrupt:
            log("任务已停止。")
        write(DONE if success else FAILED)
    return 0 if success else 1


def configure(port: int, tools_root: Path, state: Path) -> int:
    path = state / CONFIG_FILENAME
    try:
        config = load_settings(path)
    except ValueError:
        print("现有维护配置无效。保存表单即可重置配置。", file=sys.stderr, flush=True)
        config = {"selected": [], "proxy": ""}
    targets = [target.view() for target in [*discover(port, tools_root), *comparison_targets()]]
    return serve(config, targets, lambda updated: save_settings(path, updated))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "configure"))
    parser.add_argument("--tools-root", type=Path, default=DEFAULT_TOOLS_ROOT)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    try:
        if os.name != "nt":
            raise ValueError("AUTO-MAS 组件维护需要 Windows。")
        port = _validate_port(args.port)
        tools_root = args.tools_root.resolve()
        state = tools_root / STATE_DIRECTORY
        state.mkdir(parents=True, exist_ok=True)
        if args.action == "configure":
            return configure(port, tools_root, state)
        return run_action(args.action, port, tools_root, state)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        print(_redact(exc), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())

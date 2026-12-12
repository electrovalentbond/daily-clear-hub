"""Install the Hub's direct-launch option in an official MaaEnd project."""

import argparse
import json
from pathlib import Path, PurePosixPath

if __package__:
    from .maaend_direct_pretask import DIRECT_OPTION
else:
    from maaend_direct_pretask import DIRECT_OPTION


PROJECT_NAME = "DailyClearHubMaaEnd"
PROJECT_LABEL = "终末地（启动直连）"
ORIGINAL_REPOSITORY = "https://github.com/maaend/maaend"
UPDATE_KEYS = ("github", "mirrorchyan_rid", "mirrorchyanRid", "mirrorchyan_multiplatform")
FRAGMENT_PATH = "tasks/pretasks/LaunchGamePC.json"
WRAPPER_PATH = "agent/maaend_direct_pretask.py"
UPSTREAM_EXEC = "agent/go-service"
UPSTREAM_ARGS = ["--pretask", "LaunchGamePC"]
WRAPPER_EXEC = "py"
WRAPPER_ARGS = ["-3.12", "-I", "-X", "utf8", f"{{PROJECT_DIR}}/{WRAPPER_PATH}"]
OPTION = {
    "type": "switch",
    "label": "启动器直连",
    "description": "使用独立的启动环境，清除传给官方启动器的 HTTP、HTTPS 和 SOCKS 代理变量。",
    "default_case": "Yes",
    "cases": [{"name": "Yes", "label": "是"}, {"name": "No", "label": "否"}],
}


def _write(path: Path, data: bytes) -> None:
    temporary = path.with_suffix(path.suffix + ".hub-tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def patch(interface: Path) -> bool:
    project = json.loads(interface.read_text(encoding="utf-8-sig"))
    if not isinstance(project, dict):
        raise ValueError("MaaEnd interface.json 应为对象")
    name = project.get("name")
    upstream = name == "MaaEnd" and str(project.get("github") or "").rstrip("/").casefold() == ORIGINAL_REPOSITORY
    if not upstream and (name != PROJECT_NAME or any(field in project for field in UPDATE_KEYS)):
        raise ValueError("无法确认 MaaEnd 项目标识，启动器直连补丁未应用")
    imports = project.get("import")
    if not isinstance(imports, list) or not any(
        isinstance(item, str) and PurePosixPath(item).as_posix() == FRAGMENT_PATH for item in imports
    ):
        raise ValueError("MaaEnd 缺少已知的 LaunchGamePC 导入路径")

    fragment_path = interface.parent / FRAGMENT_PATH
    fragment = json.loads(fragment_path.read_text(encoding="utf-8-sig"))
    if not isinstance(fragment, dict):
        raise ValueError("MaaEnd LaunchGamePC 配置应为对象")
    task, options = fragment.get("pretask"), fragment.get("option")
    if not isinstance(task, dict) or task.get("name") != "LaunchGamePC" or not isinstance(options, dict):
        raise ValueError("MaaEnd LaunchGamePC 任务结构已变化")
    option_names = task.get("option")
    if (not isinstance(option_names, list) or not option_names
            or any(not isinstance(key, str) or key not in options for key in option_names)):
        raise ValueError("MaaEnd LaunchGamePC 的选项声明不完整")

    original = task.get("exec") == UPSTREAM_EXEC and task.get("args") == UPSTREAM_ARGS
    wrapped = task.get("exec") == WRAPPER_EXEC and task.get("args") == WRAPPER_ARGS
    if wrapped:
        if option_names.count(DIRECT_OPTION) != 1 or options.get(DIRECT_OPTION) != OPTION:
            raise ValueError("MaaEnd LaunchGamePC 已有不同的直连选项")
    elif not original or DIRECT_OPTION in options or DIRECT_OPTION in option_names:
        raise ValueError("MaaEnd LaunchGamePC 已有不同的启动配置")

    wrapper = interface.parent / WRAPPER_PATH
    wrapper_bytes = Path(__file__).with_name(wrapper.name).read_bytes()
    current_wrapper = wrapper.read_bytes() if wrapper.exists() else None
    if original and current_wrapper is not None and current_wrapper != wrapper_bytes:
        raise ValueError("MaaEnd 项目中已有不同的启动包装文件")
    if current_wrapper != wrapper_bytes:
        _write(wrapper, wrapper_bytes)
    if original:
        task.update(exec=WRAPPER_EXEC, args=WRAPPER_ARGS, option=[*option_names, DIRECT_OPTION])
        options[DIRECT_OPTION] = OPTION
        _write(fragment_path, _json_bytes(fragment))
    if upstream:
        project.update(name=PROJECT_NAME, label=PROJECT_LABEL)
        for field in UPDATE_KEYS:
            project.pop(field, None)
        _write(interface, _json_bytes(project))
    return upstream or original or current_wrapper != wrapper_bytes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", type=Path)
    args = parser.parse_args()
    try:
        patch(args.interface)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()

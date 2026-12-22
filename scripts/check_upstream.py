"""Check adapter entry points before switching AUTO-MAS to an upstream build."""

import ast
import json
import sys
from pathlib import Path


def definitions(path):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return {node.name: node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))}


def check(game, entry, version):
    root = entry.parent
    if game == "nikke":
        scheduler = definitions(entry)["NikkeAutoScript"]
        methods = {item.name: item for item in scheduler.body if isinstance(item, ast.FunctionDef)}
        if not {"start", "_loop", "_post_action", "get_next_task", "run", "__init__"} <= methods.keys():
            raise ValueError("NKAS scheduler changed")
        for name, arg in (("__init__", "config_name"), ("run", "skip_first_screenshot")):
            if arg not in {item.arg for item in methods[name].args.args}:
                raise ValueError("NKAS call signature changed")
        if not (root / "toolkit/python.exe").is_file() or not (root / "module/logger.py").is_file():
            raise ValueError("NKAS toolkit or logger missing")
        definitions(root / "module/base/resource.py")["release_resources"]
        definitions(root / "module/config/serial_state.py")["read_serial_config"]
    elif game == "dotabyss":
        module = definitions(root / "dotabyss_agent/device.py")
        if not {"GameDevice", "DeviceError"} <= module.keys():
            raise ValueError("DotAbyss device API changed")
    elif game == "pcr":
        definitions(entry)["main"]
        if not (root / "requirements.txt").is_file():
            raise ValueError("PCR requirements missing")
    else:
        project = json.loads(entry.read_text(encoding="utf-8-sig"))
        expected = {"bhxy2": "MaaBh2", "gakumas": "MaaGakumasu"}[game]
        if project["name"] != expected or project["version"].removeprefix("v") != version.removeprefix("v"):
            raise ValueError("Unexpected project or version")


if __name__ == "__main__":
    try:
        check(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError, SyntaxError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)

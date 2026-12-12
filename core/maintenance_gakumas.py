"""Import a fixed MaaGakumasu release as a separate AUTO-MAS comparison."""

import json
from pathlib import Path

from core.automas_backend import _check_success, _request, _uuid
from core.maintenance_mas import sync_source
from scripts.gakumas_compare import PROJECTS, UPDATE_FIELDS, VERSION


def register_comparison(port: int, source: Path, with_uu: bool, profiles: list[tuple[str, str, dict]]) -> str:
    name, label = PROJECTS[with_uu]
    manifest = json.loads((source / "interface.json").read_text(encoding="utf-8-sig"))
    if (manifest.get("name") != name or manifest.get("version") != VERSION
            or any(field in manifest for field in UPDATE_FIELDS)):
        raise ValueError(f"{label} · 来源没有通过固定版本核对：{source}")

    matches = []
    for kind, uid, profile in profiles:
        if kind != "MaaFWConfig":
            continue
        info = profile.get("Info") or {}
        configured = Path(info["Path"]) if info.get("Path") else None
        if configured and configured.name.casefold() == "interface.json":
            configured = configured.parent
        if configured and configured.resolve() == source.resolve():
            matches.append(uid)
        elif info.get("Name") == label:
            if configured:
                raise ValueError(f"{label} · 同名托管绑定了其它项目，请在 AUTO-MAS 核对来源目录")
            matches.append(uid)
    if len(matches) > 1:
        raise ValueError(f"{label} · 找到多个对照托管，请保留一个再试")

    if matches:
        script_id = matches[0]
    else:
        created = _request(port, "/api/scripts/add", {"type": "MaaFW"})
        _check_success(created, "创建学偶对照托管")
        script_id = _uuid(created.get("scriptId"), "托管 ID")
        reply = _request(port, "/api/scripts/update", {"scriptId": script_id, "data": {
            "Info": {"Name": label, "Controller": "PC", "Resource": "DMM"},
            "Game": {"LaunchMode": "AttachOnly"},
            "Update": {"AutoUpdateMode": "Off"},
            "Run": {"RunTimesLimit": 1},
        }})
        _check_success(reply, "保存学偶对照托管设置")
    sync_source(port, script_id, source)
    return script_id

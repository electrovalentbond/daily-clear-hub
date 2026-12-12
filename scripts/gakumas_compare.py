"""Give the MaaGakumasu v1.5.4 comparison copy a fixed, local identity."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


VERSION = "v1.5.4"
PROJECTS = {
    False: ("DailyClearHubGakumasCompare154", "学园偶像大师 v1.5.4（对照）"),
    True: ("DailyClearHubUuGakumasCompare154", "学园偶像大师 v1.5.4（UU 对照）"),
}
UPDATE_FIELDS = ("github", "mirrorchyan_rid", "mirrorchyanRid")


def pin_interface(path: Path, *, with_uu: bool = False) -> None:
    project = json.loads(path.read_text(encoding="utf-8-sig"))
    if project.get("version") != VERSION:
        raise ValueError(f"学园偶像大师对照包版本为 {project.get('version')!r}，预期 {VERSION}")
    name, label = PROJECTS[with_uu]
    if (project.get("name"), project.get("label")) == (name, label) and not any(
        field in project for field in UPDATE_FIELDS
    ):
        return
    project["name"], project["label"] = name, label
    for field in UPDATE_FIELDS:
        project.pop(field, None)
    pending = path.with_suffix(".compare.tmp")
    pending.write_text(json.dumps(project, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", type=Path)
    parser.add_argument("--with-uu", action="store_true")
    args = parser.parse_args()
    pin_interface(args.interface, with_uu=args.with_uu)


if __name__ == "__main__":
    main()

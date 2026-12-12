"""Run MaaEnd's PC launch pretask with an isolated proxy environment."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


DIRECT_OPTION = "HubMaaEndDirectLaunch"
PROXY_VARIABLES = {"http_proxy", "https_proxy", "all_proxy"}


def launch(project: Path, raw_options: str) -> int:
    options = json.loads(raw_options)
    if not isinstance(options, dict):
        raise ValueError("终末地启动选项应为 JSON 对象")
    direct = options.pop(DIRECT_OPTION, "Yes")
    if direct not in ("Yes", "No"):
        raise ValueError("终末地的「启动器直连」选项无效")

    env = os.environ.copy()
    if direct == "Yes":
        env = {key: value for key, value in env.items() if key.casefold() not in PROXY_VARIABLES}
    print(f"终末地启动网络 · {'直连' if direct == 'Yes' else '沿用进程代理'}", flush=True)

    service = project / "agent" / ("go-service.exe" if os.name == "nt" else "go-service")
    return subprocess.run(
        [str(service), "--pretask", "LaunchGamePC", json.dumps(options, ensure_ascii=False, separators=(",", ":"))],
        cwd=project,
        env=env,
        check=False,
    ).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("options", nargs="?", default="{}")
    args = parser.parse_args()
    try:
        # The installed wrapper lives beside go-service in the agent directory.
        return launch(Path(__file__).absolute().parent.parent, args.options)
    except (OSError, ValueError) as exc:
        print(f"终末地启动失败 · {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

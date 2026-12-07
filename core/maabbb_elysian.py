"""Apply the Elysian shop routing fix to the current AUTO-MAS project view."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.automas_backend import DEFAULT_PORT, _MAA_PROJECTS, _maa_project_key, _uuid
from core.maintenance_mas import source_status


ACTION = Path("agent/custom/action/ElysianRun.py")
_NAVIGATION = "    def navigate(self):\n"
_NEXT_METHOD = "    def gate_prompt(self):\n"

# Apply only to the known routing structure. Unrelated upstream edits can pass through.
_EDITS = (
    (
        "        prompt, at_name = self.gate_prompt()\n",
        "        prompt, at_name = self.gate_prompt()\n"
        "        if (not prompt and at_name == '商店' and not self.state.shop_enabled\n"
        "                and (self.shop_done or self.find(r'^商店$', [690, 250, 300, 95]))):\n"
        "            at_name = None\n",
    ),
    (
        "        if merchant and self.state.shop_enabled and not self.shop_done and self.find('商店',[690,250,300,95]):\n",
        "        # Class 13 is the stall in this room. Class 10 can be a portal to the next room.\n"
        "        if not self.state.shop_enabled and not self.shop_done and any(\n"
        "                item.get('cls_index') == 13 and item.get('score', 0) >= .55\n"
        "                for item in detected_gates):\n"
        "            self.shop_done = True\n"
        "            self.phase('绕开商店', '已识别商店摊位，跳过购买并寻找出口')\n"
        "        if merchant and self.state.shop_enabled and not self.shop_done and self.find('商店',[690,250,300,95]):\n",
    ),
    (
        "        if self.shop_done:gates=[r for r in gates if r.get('cls_index') not in (10,13)]\n",
        "        bypassing_shop = self.shop_done and not self.state.shop_enabled\n"
        "        if self.shop_done:\n"
        "            gates = [r for r in gates if r.get('cls_index') not in (10, 13)]\n"
        "        if bypassing_shop and self.state.target == '商店':\n"
        "            self.target = None\n"
        "            self.state.target = ''\n"
        "            self.lost_frames = self.prompt_missing = 0\n",
    ),
    (
        '        if self.target:\n            selected = [r for r in visible',
        "        if bypassing_shop and visible:\n"
        "            self.shop_passing = False\n"
        '        if self.target:\n            selected = [r for r in visible',
    ),
    (
        "            if self.shop_done and not visible and self.shop_steps < SHOP_PASS_STEPS:\n",
        "            if (self.shop_done and not visible and self.shop_steps < SHOP_PASS_STEPS\n"
        "                    and not (bypassing_shop and frames)):\n",
    ),
    (
        "            if frames and not visible:\n",
        "            if frames and not visible:\n"
        "                if bypassing_shop:\n"
        '                    # Averaging two doors can point straight back at the stall.\n'
        '                    frames = [min(frames, key=lambda r: (\n'
        '                        abs(r["box"][0] + r["box"][2] / 2 - 640), -r.get("score", 0)\n'
        '                    ))]\n',
    ),
)


class UnsupportedElysianSource(ValueError):
    """The installed source no longer matches the supported routing structure."""


def _patched_source(source: str) -> str:
    before, start, rest = source.partition(_NAVIGATION)
    navigation, end, after = rest.partition(_NEXT_METHOD)
    if not start or not end:
        raise UnsupportedElysianSource("未找到 Maa_bbb 的往世乐土寻路方法")
    if all(new in navigation for _, new in _EDITS):
        return source
    if any(new in navigation or navigation.count(old) != 1 for old, new in _EDITS):
        raise UnsupportedElysianSource("当前 Maa_bbb 的商店寻路结构已变更，补丁未应用")
    for old, new in _EDITS:
        navigation = navigation.replace(old, new, 1)
    return before + start + navigation + end + after


def patch_view(view: Path) -> bool:
    file = view / ACTION
    if not file.resolve().is_relative_to(view.resolve()):
        raise ValueError("往世乐土源码位于 AUTO-MAS 项目副本之外")
    original = file.read_bytes()
    newline = "\r\n" if b"\r\n" in original else "\n"
    encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    source = original.decode(encoding).replace("\r\n", "\n")
    patched = _patched_source(source)
    if patched == source:
        return False
    compile(patched, str(file), "exec")
    # Replace the view's directory entry to avoid writing through a shared payload link.
    temporary = None
    try:
        with NamedTemporaryFile(dir=file.parent, prefix=".elysian-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(patched.replace("\n", newline).encode(encoding))
        if file.read_bytes() != original:
            raise ValueError("Maa_bbb 文件正在变化，请在更新完成后再运行")
        temporary.replace(file)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True


def patch_profile(port: int, script_id: str) -> bool:
    script_id = _uuid(script_id, "托管 ID")
    if _maa_project_key(port, script_id) not in _MAA_PROJECTS["honkai3"]:
        raise ValueError("所选 AUTO-MAS 托管不是 Maa_bbb")
    status = source_status(port, script_id)
    copy_path = status.get("copyPath")
    if status.get("copyHealthy") is not True or not isinstance(copy_path, str) or not Path(copy_path).is_absolute():
        raise ValueError("找不到健康的 AUTO-MAS Maa_bbb 项目副本")
    return patch_view(Path(copy_path))


def main() -> int:
    parser = argparse.ArgumentParser(description="更新 AUTO-MAS 崩坏 3 副本的乐土商店寻路")
    parser.add_argument("--automas-port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--script-id", required=True)
    args = parser.parse_args()
    try:
        changed = patch_profile(args.automas_port, args.script_id)
    except (OSError, ValueError, SyntaxError) as exc:
        print(f"崩坏 3 乐土商店补丁未应用：{exc}", file=sys.stderr)
        return 1
    print("已应用崩坏 3 乐土商店绕行修复" if changed else "崩坏 3 乐土商店绕行修复已就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

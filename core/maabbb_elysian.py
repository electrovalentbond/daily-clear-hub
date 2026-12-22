"""Apply the Elysian shop routing fix to the current AUTO-MAS project view."""

from __future__ import annotations

import argparse
import sys
from difflib import unified_diff
from hashlib import sha256
from itertools import islice
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.automas_backend import DEFAULT_PORT, _MAA_PROJECTS, _maa_project_key, _uuid
from core.maintenance_mas import source_status


ACTION = Path("agent/custom/action/ElysianRun.py")
# Add exact pristine digests here only after reviewing a changed upstream file.
REVIEWED_SOURCE_HASHES = frozenset({
    "14a400dee42986e47f9fcc3cf8682ef9ee2438a58032cd8aa38260969beb25c9",  # v1.13.25
    "b9ae32ceabc9b25a8ecd2be764ed8a0ae8b39f8f5cadc9fed78e9331222c6696",  # v1.13.26
    "50da827658e4c09657c67589b1922d5d1c2c20949f80b58b061ee3326eb07c3b",  # v1.13.28
})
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


# v1.13.25 separates the stall prompt from gate detection. Keep its
# walk-through recovery when neither a gate nor a door frame is visible.
_SHOP_PROMPT = '        shop_prompt = self.find("商店", [690, 250, 300, 95])\n'
_PROMPT_EDITS = (
    _EDITS[0],
    (
        _SHOP_PROMPT,
        _SHOP_PROMPT
        + '        if not self.state.shop_enabled and any(\n'
        '                r.get("cls_index") == 13 and r.get("score", 0) >= .55 for r in detected_gates):\n'
        '            self.shop_done = True\n'
        '        bypassing_shop = not self.state.shop_enabled and (self.shop_done or shop_prompt)\n'
        '        if bypassing_shop and self.state.target == "商店":\n'
        '            self.target = None\n'
        '            self.state.target = ""\n'
        '            self.lost_frames = self.prompt_missing = 0\n',
    ),
    (
        "        if self.target:\n            selected = [\n",
        "        if bypassing_shop and visible:\n"
        "            self.shop_passing = shop_block = False\n"
        "        if self.target:\n            selected = [\n",
    ),
    (
        "            if shop_block:\n                if not self.shop_passing:\n",
        "            if shop_block and not (bypassing_shop and frames):\n                if not self.shop_passing:\n",
    ),
    _EDITS[-1],
)


def _edits(source: str):
    return _PROMPT_EDITS if _SHOP_PROMPT in source else _EDITS


class UnsupportedElysianSource(ValueError):
    """A Maa_bbb source file requires review before the patch can be used."""


def _navigation_region(source: str) -> tuple[str, str, str]:
    before, start, rest = source.partition(_NAVIGATION)
    navigation, end, after = rest.partition(_NEXT_METHOD)
    if not start or not end:
        missing = _NAVIGATION if not start else _NEXT_METHOD
        raise UnsupportedElysianSource(f"往世乐土寻路方法锚点缺失（{missing.strip()}）")
    return before + start, navigation, end + after


def _anchor_failures(navigation: str, *, installed: bool) -> list[str]:
    failures = []
    for old, new in _edits(navigation):
        count = navigation.count(new if installed else old)
        if count != 1:
            failures.append(f"{old.strip().splitlines()[0]}（匹配 {count} 次，应为 1 次）")
    return failures


def _without_overlay(source: str) -> str:
    if not any(new in source for _, new in _edits(source)):
        return source
    before, navigation, after = _navigation_region(source)
    if failures := _anchor_failures(navigation, installed=True):
        raise UnsupportedElysianSource("现有往世乐土补丁不完整，无法还原原始源码\n" + "\n".join(failures))
    for old, new in reversed(_edits(navigation)):
        navigation = navigation.replace(new, old, 1)
    return before + navigation + after


def _patched_source(source: str) -> str:
    clean = _without_overlay(source)
    before, navigation, after = _navigation_region(clean)
    if failures := _anchor_failures(navigation, installed=False):
        raise UnsupportedElysianSource("往世乐土补丁锚点检查失败\n" + "\n".join(failures))
    if clean != source:
        return source
    for old, new in _edits(navigation):
        navigation = navigation.replace(old, new, 1)
    return before + navigation + after


def pristine_source(path: Path) -> str:
    """Read source without our overlay, normalizing the BOM and line endings."""
    try:
        source = path.read_text(encoding="utf-8-sig")
        return _without_overlay(source)
    except (OSError, ValueError) as exc:
        raise UnsupportedElysianSource(f"无法读取或还原补丁文件 {path}\n{exc}") from exc


def check_update(previous: Path, incoming: Path) -> None:
    """Reject updates that change the tracked upstream patch file before review."""
    old, new = pristine_source(previous), pristine_source(incoming)
    try:
        compile(_patched_source(new), str(incoming), "exec")
    except (UnsupportedElysianSource, SyntaxError) as exc:
        failure = f"新版补丁预检失败（{incoming}）\n{exc}"
    else:
        failure = ""

    new_digest = sha256(new.encode("utf-8")).hexdigest()
    if old == new or new_digest in REVIEWED_SOURCE_HASHES:
        if failure:
            raise UnsupportedElysianSource(failure)
        return

    differences = list(islice(unified_diff(old.splitlines(), new.splitlines(),
                                          fromfile=str(previous), tofile=str(incoming), n=2, lineterm=""), 31))
    excerpt = [line[:220] + ("…" if len(line) > 220 else "") for line in differences[:30]]
    if len(differences) > 30:
        excerpt.append("……其余差异已省略")
    if not excerpt:
        excerpt.append("文本行内容一致，文件末尾换行不同")
    details = [f"Maa_bbb 上游改动了补丁文件 {ACTION.as_posix()}，需要先检查兼容性",
               f"本机原始源码 SHA-256 {sha256(old.encode('utf-8')).hexdigest()}",
               f"新版原始源码 SHA-256 {new_digest}", *excerpt]
    if failure:
        details.insert(1, failure)
    raise UnsupportedElysianSource("\n".join(details))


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
    view = Path(copy_path)
    try:
        return patch_view(view)
    except (OSError, ValueError, SyntaxError) as exc:
        version = status.get("sourceVersion") or "未知"
        raise UnsupportedElysianSource(
            f"托管 {script_id}（导入来源版本 {version}），文件 {view / ACTION}\n{exc}"
        ) from exc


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

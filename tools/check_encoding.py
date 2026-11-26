#!/usr/bin/env python3
"""全仓 .py 编码体检：要求 UTF-8（无 BOM）。

为什么要有这个脚本
------------------
2026-11-27 00:26 的真机报告里，CQ-all_test 的状态串全变成 `总计: 32 | ? 26 | ?? 3 | ? 0`
—— emoji 被逐字符替换成 "?"，中文却完好。这是典型的「UTF-8 源文件被按 GBK/CP936
读进来再按 UTF-8 存回去」的转码事故：一个 emoji 占 3~4 字节，落到 GBK 里没有对应字符，
每个字节都变成 "?"。机器人那边看到的就是一份「旧 + 乱码」的副本。

本脚本做三件事：
  1. 扫出所有 .py，报出编码判定（严格 UTF-8 能否解开、有无 BOM、换行风格）；
  2. 抓「已转码」的两种证据：非 UTF-8 字节、`? 通过/失败/跳过` 这种 emoji 被替换成
     "?" 的残留；再对会打 emoji 的报告插件（`EMOJI_FILES`）核对 emoji 探针是否齐；
  3. `--fix` 时把非 UTF-8 / 带 BOM 的文件就地转成 UTF-8 无 BOM，并逐个说明怎么转的。
     注意：`--fix` 救不了「? 已经替换掉 emoji」的文件（信息已丢失），那种只能重新检出。

用法
----
    python tools/check_encoding.py            # 只体检
    python tools/check_encoding.py --fix      # 体检 + 就地转换（默认备份 .bak）

退出码：0 = 全部合规；1 = 发现不合规（或转换后仍有问题）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 与 CQ-all_test 的 EMOJI_PROBE 对齐：这几个字符是报告能否正常呈现的判据。
# 只有「会打 emoji 的插件」才做这项判定 —— 其余插件本来就没有 emoji，
# 一律报「缺探针」会变成噪音，所以用 EMOJI_FILES 白名单。
EMOJI_PROBE = ("\u2705", "\u23ed", "\u274c", "\u26a0")
EMOJI_FILES = ("CQ-all_test/__init__.py",)
# 本脚本自己要引用这条症状的原样写法（否则说明书都写不清楚），跳过对它的自检
SYMPTOM_SKIP = ("tools/check_encoding.py",)

# 转码事故的通用症状：emoji 被逐字符替换成 "?"，于是源码里出现 "? 通过" / "? 失败"。
# 2026-11-27 的真机报告正是 `总计: 32 | ? 26 | ?? 3 | ? 0`，源码里就留着「? 通过」。
# 只认「字符串字面量里以 ? 开头的状态串」（`STATUS_PASS = "? 通过"` 这种），
# 免得把注释里描述这条规则的文字也当成症状。
QUESTION_MARK_SYMPTOM = re.compile(r"""["']\?\s*(通过|失败|跳过|环境受限)""")
SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv",
    "site-packages", ".idea", ".vscode", ".mypy_cache", ".pytest_cache",
}
# 转换顺序：先试中文站最常见的历史编码，再试 Windows 默认西文代码页
FALLBACK_ENCODINGS = ("gb18030", "gbk", "utf-16", "cp1252")


def iter_py_files(root: Path):
    for path in sorted(root.rglob("*.py")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path


def inspect(path: Path) -> dict:
    """返回该文件的编码判定结果。"""
    raw = path.read_bytes()
    info = {
        "path": path, "bytes": len(raw), "bom": "", "utf8": True,
        "decoded_by": "utf-8", "crlf": b"\r\n" in raw,
        "fffd": 0, "emoji_missing": [], "text": "", "question_marks": 0,
    }
    if raw.startswith(b"\xef\xbb\xbf"):
        info["bom"] = "UTF-8 BOM"
    elif raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        info["bom"] = "UTF-16 BOM"
    body = raw[3:] if info["bom"] == "UTF-8 BOM" else raw
    try:
        info["text"] = body.decode("utf-8")
    except UnicodeDecodeError:
        info["utf8"] = False
        info["decoded_by"] = ""
        for encoding in FALLBACK_ENCODINGS:
            try:
                info["text"] = body.decode(encoding)
                info["decoded_by"] = encoding
                break
            except Exception:
                continue
    if info["text"]:
        info["fffd"] = info["text"].count("\ufffd")
        info["emoji_missing"] = [code for code in EMOJI_PROBE if code not in info["text"]]
        info["question_marks"] = len(QUESTION_MARK_SYMPTOM.findall(info["text"]))
    return info


def verdict(info: dict, rel: str = "") -> str:
    """返回空串表示合规，否则返回问题描述。rel 为仓库相对路径。"""
    if info["bom"]:
        return f"带 {info['bom']}（要求无 BOM）"
    if not info["utf8"]:
        return f"非 UTF-8（只能按 {info['decoded_by'] or '未知编码'} 解出）"
    if info["fffd"]:
        return f"含 {info['fffd']} 个 U+FFFD 替换字符"
    if info["question_marks"] and rel not in SYMPTOM_SKIP:
        return (f"出现 {info['question_marks']} 处「? 通过/失败/跳过」形态"
                f"（emoji 被逐字符替换成 ? 的典型症状）")
    return ""


def fix(path: Path, info: dict, backup: bool) -> str:
    """把文件就地转成 UTF-8 无 BOM，保留原有换行风格。"""
    if not info["text"]:
        return "无法解码，跳过"
    if backup:
        path.with_suffix(path.suffix + ".bak").write_bytes(path.read_bytes())
    data = info["text"].encode("utf-8")
    path.write_bytes(data)
    source = info["decoded_by"] or "未知编码"
    note = f"已转换：{source}{(' + ' + info['bom']) if info['bom'] else ''} → UTF-8 无 BOM"
    return note + ("（备份 .bak）" if backup else "")


def main() -> int:
    parser = argparse.ArgumentParser(description="检查/转换全仓 .py 为 UTF-8 无 BOM")
    parser.add_argument("--fix", action="store_true", help="就地转换不合规的文件")
    parser.add_argument("--no-backup", action="store_true", help="--fix 时不写 .bak 备份")
    parser.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    files = list(iter_py_files(root))
    problems = 0
    emoji_missing = 0
    fixed = 0
    print(f"扫描 {root}：{len(files)} 个 .py")
    for path in files:
        info = inspect(path)
        rel = path.relative_to(root).as_posix()
        issue = verdict(info, rel)
        if issue:
            problems += 1
            convertible = bool(info["bom"]) or not info["utf8"]
            print(f"  ✘ {rel}: {issue}")
            if args.fix and convertible:
                print(f"      {fix(path, info, not args.no_backup)}")
                fixed += 1
            elif args.fix:
                # "?" 已经把 emoji 整个替换掉了，转码救不回来，只能重新检出
                print("      （跳过：emoji 已被 ? 替换，信息已丢失，需重新检出该文件）")
        elif rel in EMOJI_FILES and info["emoji_missing"]:
            # 合法 UTF-8 但 emoji 探针没了：多半是被转码过的副本
            # （转码后的文件仍是合法 UTF-8，光看 strict decode 查不出来）
            emoji_missing += 1
            marks = " ".join(f"\\u{ord(ch):04x}" for ch in info["emoji_missing"])
            print(f"  ! {rel}: 合法 UTF-8，但缺 emoji 探针 {marks}（疑似被转码过的副本）")

    print()
    print(f"结论: 不合规 {problems} 个" + (f"，已转换 {fixed} 个" if args.fix else "")
          + f"；emoji 探针缺失 {emoji_missing} 个；合计扫描 {len(files)} 个")
    if problems and not args.fix:
        print("提示: 加 --fix 可就地转换为 UTF-8 无 BOM（默认留 .bak 备份）。")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

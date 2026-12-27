"""
Gensokyo-NewQQ CQ 码自动化测试插件

触发词: alltest / 完全测试（注意：不是「自动测试」）
权限: 仅超级用户 (SUPERUSERS)
场景: 群聊 + 私聊 均可触发（无需 @）

测试覆盖 (共42项):
  - 安全 (8项): [CQ:active] 私聊/频道, keyMap 完整性, reply 去重, 控制型 key 跳过等
  - 需谨慎 (4项): video/music 段模式, markdown 私聊, avatar 段模式, 频道私信媒体
  - 群聊扩展 (6项): 卡片/输入状态/流式消息/文件/@段/图文混合
  - 高风险 (2项): 频道扩展 CQ 码, 论坛媒体
  - 新增API (9项): PR #70 只读 API（成员/黑名单/菜单/面板，未内邀报错属预期）
    + Phase 2: get_group_announces、suggest_prompt 合法/违规、撤回幂等
  - 新增CQ码 (6项): md-only markdown 段回归, group_info 展开, set_group 防误触
    + Phase 2: [CQ:at,qq=all] @全体、单聊卡片 msg_type=8
  - 新增事件 (4项): 官方 2026-12 四个入站事件，只能观测不能主动触发（报告一律标 ⏭️）
  - 破坏性操作 (3项): 不自动执行，附手动验证指引
  注: Phase 2 各项面向主仓 PR #77（未合并）行为，旧构建下相关项 ❌/⚠️ 属预期。

使用方法:
  将本文件放入 nonebot2 插件的加载目录，在 .env 中配置 SUPERUSERS 后
  向机器人发送 "alltest"（或 "完全测试"）即可触发。
  注：旧文案这里写的 "自动测试" 是错的，那个词不会触发任何东西。

自检:
  启动消息与报告头都会打印「编码 / 载荷自检」（文件编码 + emoji 探针 + 载荷指纹），
  用来一眼分辨「跑的是不是本仓最新那份 UTF-8 原件」——2026-11-27 真机就出过
  旧副本 + 被转码副本：emoji 全变 "?"、没有 ⚠️ 环境受限 栏、没有载荷指纹。
"""

import asyncio
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

from nonebot import get_plugin_config, on_command, on_message, require
from nonebot.adapters import Event
from nonebot.matcher import Matcher
from nonebot.params import CommandArg
from nonebot.permission import SUPERUSER
from nonebot.plugin import PluginMetadata
from nonebot.rule import command, to_me
from pydantic import BaseModel, Field

# ---------- 元数据 ----------

__plugin_meta__ = PluginMetadata(
    name="Gensokyo CQ 码自动测试",
    description="自动测试 Gensokyo-NewQQ 的所有 CQ 码处理路径，涵盖安全/需谨慎/高风险三类修复",
    usage="发送「alltest」或「完全测试」触发（仅超级用户，群聊/私聊均可）",
    type="application",
    config=None,
)

# ---------- 配置 ----------


class Config(BaseModel):
    """插件配置项"""

    gensokyo_test_group_id: Optional[str] = Field(
        default=None, description="测试用群 ID（留空自动使用触发消息的群）"
    )
    gensokyo_test_user_id: Optional[str] = Field(
        default=None, description="测试用用户 ID（留空自动使用触发者的虚拟 ID）"
    )
    gensokyo_test_file_url: Optional[str] = Field(
        default=None,
        description="文件类用例使用的可直链 URL（留空用插件内置默认值，见 TEST_FILE_URL）",
    )


plugin_config = get_plugin_config(Config)

# ---------- 规则 ----------
# 仅超级用户，且必须使用指令 alltest 或 完全测试 才可触发
# 注：当前 NoneBot 版本 on_command 首参为 cmd，aliases 注册额外命令名。
auto_test = on_command(
    "alltest",
    aliases={"完全测试"},
    permission=SUPERUSER,
    priority=1,
    block=True,
)


# ---------- 工具函数 ----------

def _cq(tag: str, **kwargs) -> str:
    """构建 CQ 码"""
    params = ",".join(f"{k}={v}" for k, v in kwargs.items())
    return f"[CQ:{tag},{params}]" if params else f"[CQ:{tag}]"


# ---------- [CQ:stream] 载荷形态（2026-11-27 纠正） ----------
# 两侧实现的真实现状（取证）：
#   Go   handlers/cqcode.go:41   streamPattern = \[CQ:stream,type:(\w+),qq:(\d+)\]
#        handlers/cqcode_pipeline.go:157  只取 submatch[1]=type / submatch[2]=qq
#   Rust crates/gensokyo-protocol/src/outbound.rs:1533 stream_from_segment
#        只取 type / qq（qq 必须纯数字，缺了就把整段按字面保留）
# 也就是说**合法形态只有「[CQ:stream,type:<阶段>,qq:<数字>]」（冒号分隔）**。
# 2026-11-27 00:26 真机报告里插件发的是
#   [CQ:stream,type=start,data={"content":"流式消息开始测试"}]
# 两侧都不认 → 整段字面量被当正文发给用户（聊天窗口里真看到了这行字），
# 而回执照样 retcode=0、报告还是 ✅ —— 这就是「回执成功」掩盖载荷缺陷的典型。
# start 必须带 qq：Go 用 qq 当 streamCache 的键（send_private_msg.go:113），
# 缺了既进不了续片（mid）也进不了终片（finish）。
STREAM_LITERAL = "[CQ:stream"
STREAM_CQ_RE = re.compile(r"^\[CQ:stream,type:(start|mid|finish),qq:\d+\]$")


def _stream_cq(kind: str, qq: str) -> str:
    """构建合法形态的 [CQ:stream] 载荷（冒号分隔，见上面的取证）。"""
    return f"[CQ:stream,type:{kind},qq:{qq}]"


def _stream_payload_error(payload: str) -> str:
    """载荷合法返回空串；非法返回可直接写进报告的失败原因。

    这是本地断言：载荷形态一旦退化（比如又写回 type=…,data={…}），用例直接 ❌，
    不必等用户在聊天窗口里看见那行字才发现。
    """
    if STREAM_CQ_RE.match(payload):
        return ""
    if ",type=" in payload:
        return ("用了「=」分隔或 data= 载荷；Go 的 streamPattern 只认"
                " [CQ:stream,type:<start|mid|finish>,qq:<纯数字>]"
                "（handlers/cqcode.go:41），Rust 的 StreamPayload 同样只取 type/qq")
    if ",qq:" not in payload:
        return "缺 qq：start 阶段必须带 qq（Go 用 qq 当 streamCache 的键，缺了发不出去）"
    return f"形态不匹配 {STREAM_CQ_RE.pattern}"


def _seg(type_: str, **data) -> dict:
    """构建消息段"""
    return {"type": type_, "data": data}


def _text(text: str) -> dict:
    return _seg("text", text=text)


def _image(file: str) -> dict:
    return _seg("image", file=file)


def _record(file: str) -> dict:
    return _seg("record", file=file)


def _video(file: str) -> dict:
    return _seg("video", file=file)


def _at(qq: str) -> dict:
    return _seg("at", qq=qq)


def _reply(id_: str) -> dict:
    return _seg("reply", id=id_)


def _markdown(data: str) -> dict:
    return _seg("markdown", data=data)


def _active(type_: str = "", sub_type: str = "") -> dict:
    data = {}
    if type_:
        data["type"] = type_
    if sub_type:
        data["sub_type"] = sub_type
    return _seg("active", **data)


def _avatar(qq: str) -> dict:
    return _seg("avatar", qq=qq)


def _file(file: str, file_name: str = "") -> dict:
    data = {"file": file}
    if file_name:
        data["file_name"] = file_name
    return _seg("file", **data)


def _member(type_: str, group_id: str, user_id: str) -> dict:
    return _seg("member", type=type_, group_id=group_id, user_id=user_id)


# ---------- 载荷指纹（识别"机器人是否在跑旧文件"） ----------
# 2026-11-25 真机踩坑：插件文件改了但 nonebot 没重载，日志里仍是旧载荷
# （card 带 " thumbnail"、input_notify 带正文尾巴、文件用 example.com）。
# 这里把「版本号 + 本文件 sha1 前 10 位 + 绝对路径」打进启动消息与报告头，
# 一眼就能确认 bot 实际加载的是哪一份文件。
PLUGIN_REVISION = "2026-12-27a"
_PLUGIN_FILE = Path(__file__).resolve()
try:
    PLUGIN_SHA1 = hashlib.sha1(_PLUGIN_FILE.read_bytes()).hexdigest()[:10]
except Exception:  # 文件不可读时不影响主流程
    PLUGIN_SHA1 = "unknown"


def _payload_tag() -> str:
    """载荷标识：版本 + sha1 + 绝对路径（用于排查旧载荷/重复副本）。"""
    return f"{PLUGIN_REVISION} sha1={PLUGIN_SHA1} {_PLUGIN_FILE}"


# ---------- 文件类用例的直链资源 ----------
# 历史坑（两代都是假失败来源）：
#   1) 原 https://example.com/test.txt 是占位地址，必然 404 / QQ 侧「富媒体文件下载失败」；
#   2) 上一版换成 raw.githubusercontent.com 的 readme.md —— 本机实测 HEAD 20s 超时
#      （该域名在国内容易不可达），换汤不换药。
# 文件由服务端下载，必须选「国内外都能直连」的资源：
#   现默认 https://www.qq.com/robots.txt —— text/plain、几十字节、腾讯自有域名，
#   本机 Invoke-WebRequest 实测 200 text/plain bytes=73。
# 可通过 .env 的 GENSOKYO_TEST_FILE_URL 覆盖（换内网/自建直链时用）。
TEST_FILE_URL = "https://www.qq.com/robots.txt"
TEST_FILE_NAME = "gensokyo-test.txt"
# 备选（实测均 200：baidu 2814B、bing 2676B、qq 73B）
TEST_FILE_URL_FALLBACKS = (
    "https://www.baidu.com/robots.txt",
    "https://www.bing.com/robots.txt",
    "https://www.qq.com/robots.txt",
)


# ---------- 卡片类用例的 pic 直链资源 ----------
# QQ 对卡片 pic_url 自行转存：外部图（如 picsum.photos）转存失败回
# 50035007「图片转存失败」（真机 echo14/38 实证）；q.qlogo.cn 是 QQ 自家
# CDN，转存成功（file_type=1 200）。与头像用例同源：appid + 触发者 openid。
CARD_TEST_PIC_URL = "https://q.qlogo.cn/qqapp/102848039/D8FB64288B16F160289247BA495B7233/640"


def _test_file_url() -> str:
    return plugin_config.gensokyo_test_file_url or TEST_FILE_URL


# ---------- 编码 / 载荷自检（一眼看出「部署的是旧副本 / 被转码副本」） ----------
# 2026-11-27 00:26 的真机报告写着：总计: 32 | ? 26 | ?? 3 | ? 0
#   - 所有 emoji 被逐字符替换成 "?"（中文完好）→ 文件被 GBK/CP936 之类转过码；
#   - 没有 ⚠️ 环境受限 栏、也没有载荷指纹行 → 跑的是 11-25 之前的旧版插件。
# 只靠状态串分辨不出这两件事，所以启动消息与报告头都打印「编码自检」：
# 文件编码（含 BOM / 严格 UTF-8 是否解得开）、emoji 探针（源码 + 内存两路）、载荷指纹。
# 任一异常都在报告最前面挂号，并直接提示「部署的是旧/被转码的副本」。

# emoji 探针：(码位, 报告里必须出现的形态)。这里故意写成 \uXXXX 转义 ——
# 源文件被转码时转义本身不会变，探针才能老实报出「emoji 已经没了」。
EMOJI_PROBE: tuple[tuple[str, str], ...] = (
    ("\u2705", "✅"),
    ("\u23ed\ufe0f", "⏭️"),
    ("\u274c", "❌"),
    ("\u26a0\ufe0f", "⚠️"),
)

# 同目录扫描上限（防止部署目录里塞了 node_modules 之类拖慢报告）
MAX_ENC_SCAN_FILES = 400
SKIP_SCAN_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv", "site-packages",
    ".idea", ".vscode", ".mypy_cache", ".pytest_cache",
}


def _payload_samples() -> dict:
    """真机回归最相关的几条载荷形态（改动会让 payload_sha1 变）。"""
    return {
        "stream": _stream_cq("start", "{qq}"),
        "stream_rule": STREAM_CQ_RE.pattern,
        "input_notify": _cq("input_notify", type="1", second="60"),
        "card_keys": "title,desc,pic,url",
        "group_info": "[CQ:group_info,field=member_count]",
        "file_url": _test_file_url(),
    }


def _payload_digest() -> str:
    """载荷指纹：与 PLUGIN_SHA1 互补 —— sha1 认「文件」，payload_sha1 认「载荷形态」。

    转码/重存会改文件 sha1 但不动载荷；反过来改了载荷，两个指纹都会变。
    两个都打出来，才能一句话回答「bot 到底在跑哪一版载荷」。
    """
    blob = json.dumps(_payload_samples(), ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:10]


def _source_probe() -> dict:
    """读自己的源文件字节，判断编码、BOM 与转码痕迹。"""
    info = {
        "path": str(_PLUGIN_FILE), "bytes": 0, "bom": "", "utf8": None,
        "decoded_by": "", "crlf": False, "fffd": 0, "emoji": {}, "error": "",
    }
    try:
        raw = _PLUGIN_FILE.read_bytes()
    except Exception as exc:  # 文件读不到也就没有编码结论，别把报告搞崩
        info["error"] = f"读不到源文件（{exc}）"
        return info
    info["bytes"] = len(raw)
    if raw.startswith(b"\xef\xbb\xbf"):
        info["bom"] = "UTF-8 BOM"
    elif raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        info["bom"] = "UTF-16 BOM"
    body = raw[3:] if info["bom"] == "UTF-8 BOM" else raw
    text = ""
    try:
        text = body.decode("utf-8")
        info["utf8"] = True
        info["decoded_by"] = "utf-8"
    except UnicodeDecodeError:
        info["utf8"] = False
        for encoding in ("gb18030", "utf-16", "cp1252"):
            try:
                text = body.decode(encoding)
                info["decoded_by"] = encoding
                break
            except Exception:
                continue
    info["crlf"] = b"\r\n" in raw
    if text:
        info["fffd"] = text.count("\ufffd")
        # 判定用码位（\uXXXX 转义，转码也改不动它），展示用字形
        info["emoji"] = {mark: (code in text) for code, mark in EMOJI_PROBE}
    return info


def _memory_emoji_probe() -> dict:
    """内存里的常量是否还带 emoji（被转码成 "?" 的第一现场）。"""
    return {
        "✅": STATUS_PASS.startswith("\u2705"),
        "⏭️": STATUS_SKIP.startswith("\u23ed"),
        "❌": STATUS_FAIL.startswith("\u274c"),
        "⚠️": STATUS_ENV.startswith("\u26a0"),
    }


def _encoding_verdict(src: dict, mem: dict) -> tuple:
    """返回 (是否正常, 问题列表)。问题列表能直接写进报告。"""
    problems = []
    if src["error"]:
        problems.append(src["error"])
    if src["bom"]:
        problems.append(f"源码带 {src['bom']}（本仓要求 UTF-8 无 BOM）")
    if src["utf8"] is False:
        problems.append(
            f"源码不是严格 UTF-8（只能按 {src['decoded_by'] or '未知编码'} 解出）→ 被转过码")
    if src["fffd"]:
        problems.append(f"源码含 {src['fffd']} 个 U+FFFD 替换字符 → 被转过码")
    missing = [mark for mark, ok in src["emoji"].items() if not ok]
    if src["emoji"] and missing:
        problems.append(
            f"源码里已找不到 emoji 探针 {' '.join(missing)} → 旧副本或被逐字符替换")
    broken = [mark for mark, ok in mem.items() if not ok]
    if broken:
        problems.append(f"内存常量已不含 {' '.join(broken)}（emoji 变成 ? 的典型症状）")
    return (not problems), problems


def _encoding_alarm(problems: list) -> list:
    return [
        "⚠️⚠️ 部署副本告警：当前加载的不是本仓最新 UTF-8 原件",
        "",
        *[f"  - {problem}" for problem in problems],
        "",
        "  典型成因（2026-11-27 00:26 真机报告即此）：旧版插件 + 被 GBK/CP936 转过码，",
        "  emoji 全变 ?、没有 ⚠️ 环境受限 栏、也没有本自检块。这种报告不能当回归结论。",
        "  处置：① 核对上面「文件」路径确实是仓库里这一份（同一台机器别放两份副本）；",
        "        ② 用 UTF-8 无 BOM 重新检出/复制；③ 让 nonebot 重载或重启后再跑。",
    ]


def _scan_plugin_encodings() -> dict:
    """扫「插件目录」下其它 .py 的编码，找出非 UTF-8 / 带 BOM 的文件。

    部署形态有两种：整个仓放进插件目录（则扫全仓），或只放 CQ-all_test 一个包
    （则扫同级插件）。两种都对得上，属于 best-effort 体检，失败不影响主流程。
    """
    root = _PLUGIN_FILE.parent.parent
    rows, total, truncated = [], 0, False
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_SCAN_DIRS]
            for name in filenames:
                if not name.endswith(".py"):
                    continue
                path = Path(dirpath) / name
                if path == _PLUGIN_FILE:
                    continue
                total += 1
                if total > MAX_ENC_SCAN_FILES:
                    truncated = True
                    break
                try:
                    raw = path.read_bytes()
                except Exception:
                    continue
                note = ""
                if raw.startswith(b"\xef\xbb\xbf"):
                    note = "UTF-8 BOM"
                else:
                    try:
                        raw.decode("utf-8")
                    except UnicodeDecodeError:
                        note = "非 UTF-8"
                if note:
                    try:
                        shown = path.relative_to(root).as_posix()
                    except ValueError:
                        shown = path.as_posix()
                    rows.append(f"{shown}（{note}）")
            if truncated:
                break
    except Exception as exc:
        return {"root": str(root), "total": total, "bad": rows, "error": str(exc)}
    return {"root": str(root), "total": total, "bad": rows, "error": ""}


def _encoding_report_lines() -> list:
    """报告头的编码自检块（异常时置顶报警）。"""
    src = _source_probe()
    mem = _memory_emoji_probe()
    ok, problems = _encoding_verdict(src, mem)
    scan = _scan_plugin_encodings()
    emoji_ok = bool(src["emoji"]) and all(src["emoji"].values()) and all(mem.values())
    utf8_state = {True: "通过", False: "失败", None: "无法判断"}[src["utf8"]]
    lines = []
    if not ok:
        lines.extend(_encoding_alarm(problems))
        lines.append("")
    lines.extend([
        "--- 🔎 编码 / 载荷自检 ---",
        f"文件: {src['path']}",
        f"编码: {src['decoded_by'] or '未知'}（{src['bom'] or '无 BOM'}）"
        f" | 严格 UTF-8 解码: {utf8_state}"
        f" | 换行: {'CRLF' if src['crlf'] else 'LF'}"
        f" | 大小: {src['bytes']} B",
        f"Python: {sys.version.split()[0]} | 默认编码: {sys.getdefaultencoding()}"
        f" | stdio: {getattr(sys.stdout, 'encoding', '未知')}",
        f"emoji 探针: {' '.join(mark for _, mark in EMOJI_PROBE)}"
        f" → {'完整 ✔' if emoji_ok else '缺失 ✘'}"
        f"（源码 {'全中' if src['emoji'] and all(src['emoji'].values()) else '有缺'}"
        f" / 内存 {sum(1 for value in mem.values() if value)}/{len(mem)}）",
        f"载荷指纹: rev={PLUGIN_REVISION} file_sha1={PLUGIN_SHA1}"
        f" payload_sha1={_payload_digest()}",
        "stream 载荷: " + _stream_cq("start", "<虚拟号>")
        + "（冒号语法，start 必须带 qq；旧形态 type=…,data=… 两侧都不认）",
        f"同目录扫描: {scan['total']} 个 .py，非 UTF-8 / 带 BOM: "
        f"{'扫描失败' if scan['error'] else len(scan['bad'])}",
    ])
    for row in scan["bad"]:
        lines.append(f"  ⚠️ {row}")
    if scan["error"]:
        lines.append(f"  （{scan['error']}）")
    lines.append("结论: " + (
        "✅ 部署副本正常（编码与载荷指纹都与本仓最新文件一致）" if ok
        else "❌ 编码自检未通过，见上方告警（这份报告不能当回归结论）"))
    lines.append("")
    return lines


def _encoding_brief() -> str:
    """启动消息用的一行版编码自检。"""
    src = _source_probe()
    mem = _memory_emoji_probe()
    ok, problems = _encoding_verdict(src, mem)
    state = "✅ 正常" if ok else "⚠️ 异常: " + "；".join(problems)
    return (
        f"编码自检: {state}\n"
        f"  文件: {src['decoded_by'] or '未知'}（{src['bom'] or '无 BOM'}）"
        f" | emoji 探针: {'完整' if all(mem.values()) else '缺失'}"
        f" | 载荷指纹: rev={PLUGIN_REVISION} payload_sha1={_payload_digest()}")


# ---------- 测试结果收集器 ----------

STATUS_PASS = "✅ 通过"
STATUS_SKIP = "⏭️ 跳过"
STATUS_FAIL = "❌ 失败"
# 「环境受限」一栏的标题也做成常量：编码自检（_memory_emoji_probe）要拿它当 ⚠️ 探针，
# 硬编码字面量的话，哪天这行被转码就只剩一份坏样本可以比对。
STATUS_ENV = "⚠️ 环境受限"

# 状态串是「固定前缀 + 可选原因」的形态，例如：
#   "✅ 通过" / "✅ 通过（event 无 message_id）"
#   "❌ 失败: ActionFailed(...) retcode=11253 ..."
# 因此一律用 startswith 判定前缀，绝不能做等值比较 —— 2026-11-25 的报告
# "总计: 32 | ✅ 27 | ⏭️ 3 | ❌ 0" 就是这么来的：带原因的状态串两边都不匹配，
# 27+3+0=30 ≠ 32，2 条被静默吞掉。
PASS_PREFIX = "✅"
SKIP_PREFIX = "⏭"

# 「环境受限」识别规则：只在状态为 ❌ 时参与归类，命中则单列 ⚠️，不计入回归失败。
# 依据 2026-11-25 真机实测的上游/本机限制（438/11253 是 QQ 开放平台错误码）。
ENV_LIMIT_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("40034122",), "上游 40034122：召回消息超出可召回时间区间"),
    (("40034138",), "上游 40034138：引用消息越权/跨会话"),
    (("11253",), "上游 11253：应用无该接口访问权限（bot 未内邀）"),
    (("silk", "ffmpeg", "pts"), "本机缺 ffmpeg/pts：silk 语音编解码不可用"),
    (("404", "Not Found", "富媒体文件下载失败", "下载失败", "下载超时"),
     "外部 URL 不可直链下载（404 / 下载失败 / 超时）"),
)


def _detect_env_reason(*texts: str) -> str:
    """从状态/明细文本里识别已知环境受限原因，未命中返回空串。"""
    blob = " ".join(t for t in texts if t)
    for keywords, reason in ENV_LIMIT_RULES:
        if any(k in blob for k in keywords):
            return reason
    return ""


def _escape_report_cq(text: str) -> str:
    """把报告文本里的 [CQ: 字面量与官方渲染标签转义成不触发的展示形态（仅展示层，不影响载荷）。

    报告原样发群：文本内嵌活 [CQ:at,qq=all]（用例名/明细/回执原文都可能带出）
    会被 Gensokyo 渲染成真 @全体，吃掉每群每日 1 次配额 → 报告发送本身回
    40034142。官方渲染标签 <qqbot-at-everyone />、<qqbot-at-user ...>、<@...>
    同样是活的 @全体/@用户 标记（2026-12-27 真机实证：@全体用例明细带
    「（<qqbot-at-everyone /> 渲染）」，报告仍回 40034142）。故尖括号一律转
    全角 ＜/＞：可见、不可被客户端剥离还原，且任何官方标签形态都漏不过去。
    各单项测试载荷走 send_test 单独发送，不经过这里。
    """
    return text.replace("[CQ:", "［CQ:").replace("<", "＜").replace(">", "＞")


class TestResult:
    def __init__(self):
        self.tests: list[dict] = []
        self.start_time = time.time()

    def add(self, category: str, name: str, status: str, detail: str = "",
            env_hint: str = ""):
        """记录一条用例。

        env_hint: 该用例「失败时」已知的环境/上游限制原因（仅影响 ❌ 归类）。
                  留空时按 ENV_LIMIT_RULES 从 status/detail 自动识别。
        """
        self.tests.append({
            "category": category,
            "name": name,
            "status": status,
            "detail": detail,
            "env_hint": env_hint,
        })

    def env_reason(self, test: dict) -> str:
        return test.get("env_hint") or _detect_env_reason(
            test["status"], test["detail"])

    def classify(self, test: dict) -> str:
        """把一条用例归入 pass / skip / fail / env / unknown（前缀判定）。"""
        status = test["status"]
        if status.startswith(PASS_PREFIX):
            return "pass"
        if status.startswith(SKIP_PREFIX):
            return "skip"
        if status.startswith(STATUS_FAIL):
            return "env" if self.env_reason(test) else "fail"
        return "unknown"

    def counts(self) -> dict:
        tally = {"pass": 0, "skip": 0, "fail": 0, "env": 0, "unknown": 0}
        for test in self.tests:
            tally[self.classify(test)] += 1
        return tally

    def summary(self) -> str:
        elapsed = time.time() - self.start_time
        total = len(self.tests)
        tally = self.counts()
        passed, skipped = tally["pass"], tally["skip"]
        failed, env = tally["fail"], tally["env"]
        unknown = tally["unknown"]
        accounted = passed + skipped + failed + env

        lines = [
            "===== Gensokyo CQ 码自动测试报告 =====",
            f"测试时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"载荷: {_payload_tag()}",
        ]
        # 编码 / 载荷自检块紧跟载荷行：旧副本、被转码副本、载荷形态退化都在这里现形
        lines.extend(_encoding_report_lines())
        lines.extend([
            f"耗时: {elapsed:.1f}s",
            f"总计: {total} | ✅ {passed} | ⏭️ {skipped} | ❌ {failed} | {STATUS_ENV} {env}",
            f"核对: ✅{passed}+⏭️{skipped}+❌{failed}+⚠️{env}"
            f" = {accounted} / 总计 {total}"
            f" → {'一致 ✔' if accounted == total else '不一致 ✘'}",
            "图例: ✅=通过 ⏭️=跳过 ❌=疑似回归失败（需排查）"
            " ⚠️=环境受限（上游错误码/本机缺依赖/外部 URL 不可达，不计入回归失败）",
            "",
        ])
        if unknown:
            names = ", ".join(t["name"] for t in self.tests
                              if self.classify(t) == "unknown")
            lines.append(f"⚠️ 有 {unknown} 条用例状态无法归类（既非 ✅/⏭️/❌ 前缀）：{names}")
            lines.append("")

        # 环境受限单列（不计入 ❌）
        env_items = [t for t in self.tests if self.classify(t) == "env"]
        if env_items:
            lines.append(f"--- {STATUS_ENV}（不计入 ❌，共 {len(env_items)} 项） ---")
            for t in env_items:
                lines.append(f"  {t['name']} → {self.env_reason(t)}")
                lines.append(f"    原始状态: {t['status']}")
            lines.append("")

        # 回归失败单列（必须逐条排查）
        fail_items = [t for t in self.tests if self.classify(t) == "fail"]
        if fail_items:
            lines.append(f"--- ❌ 疑似回归失败（需排查，共 {len(fail_items)} 项） ---")
            for t in fail_items:
                lines.append(f"  {t['name']} → {t['status']}")
                if t["detail"]:
                    lines.append(f"    {t['detail']}")
            lines.append("")

        # 动态收集分类（按插入顺序去重），避免硬编码漏掉新增分组（如群聊扩展）
        categories = []
        for t in self.tests:
            if t["category"] not in categories:
                categories.append(t["category"])
        for cat in categories:
            items = [t for t in self.tests if t["category"] == cat]
            if not items:
                continue
            lines.append(f"--- {cat} ({len(items)}项) ---")
            for t in items:
                kind = self.classify(t)
                mark = "  ⚠️环境受限" if kind == "env" else ""
                lines.append(f"  {t['status']} {t['name']}{mark}")
                if t["detail"]:
                    lines.append(f"    {t['detail']}")
            lines.append("")

        lines.append("====================================")
        text = "\n".join(lines)

        # 报告自身也要过一遍 emoji 探针：如果这份文本里已经找不到 ✅⏭️❌⚠️，
        # 说明链路上还有地方在转码（本文件、matcher.send 的编码、或者对端），
        # 这正是 2026-11-27 报告「总计: 32 | ? 26 | ?? 3 | ? 0」的形态，必须显式报警。
        lost = [code for code, _ in EMOJI_PROBE if code not in text]
        if lost:
            text = (
                "⚠️⚠️ 报告自身 emoji 缺失（"
                + " ".join(f"\\u{ord(code):04x}" for code in lost) + "）：这份报告的统计行"
                "已经退化成 ? 形态，不能当回归结论。先看下面「编码 / 载荷自检」块，"
                "大概率跑的是旧/被转码副本。\n" + text)
        # 发送前统一转义：报告可能内嵌活 [CQ: 字面量 / 官方渲染标签（见 _escape_report_cq）
        return _escape_report_cq(text)


result = TestResult()


# ---------- 测试发送辅助 ----------


# 最近一次 call_api 的原始回执（截断展示用）。
# 明细里带上它能一眼看出「服务端到底回了什么」，而不是只有一句 ✅。
_LAST_RECEIPT: dict = {"raw": ""}


def _last_receipt(limit: int = 200) -> str:
    raw = _LAST_RECEIPT.get("raw", "")
    return raw if len(raw) <= limit else raw[:limit] + "…"


async def _call_api(bot, event, msg_type: str, message):
    """按场景选 action 名发一条消息，返回原始回执。"""
    if msg_type in ("group", "card"):
        gid = plugin_config.gensokyo_test_group_id or event.group_id
        return await bot.call_api("send_group_msg", group_id=gid, message=message)
    if msg_type in ("private", "stream", "input_notify"):
        uid = plugin_config.gensokyo_test_user_id or event.user_id
        return await bot.call_api("send_private_msg", user_id=uid, message=message)
    if msg_type == "wakeup":
        uid = plugin_config.gensokyo_test_user_id or event.user_id
        return await bot.call_api("send_private_msg_wakeup", user_id=uid, message=message)
    raise ValueError(f"未知 msg_type: {msg_type}")


async def send_test(bot, event, msg_type: str, message, label: str,
                    forbid: tuple = ()):
    """发送测试消息并返回状态串（✅ 前缀 = 通过，❌ 前缀 = 失败）。

    forbid: 回执/异常文本里**不允许**出现的字面量（如 "[CQ:stream"）。
            2026-11-27 的教训：CQ 码形态两侧都不认时，服务端把整段字面量当正文
            发给了用户，回执照样 retcode=0 —— 只断言「回执成功」就会把它 ✅ 掉。
            命中 forbid 一律判 ❌，并在明细里带出回执原文。
    """
    _LAST_RECEIPT["raw"] = ""
    try:
        resp = await _call_api(bot, event, msg_type, message)
    except Exception as e:
        _LAST_RECEIPT["raw"] = str(e)
        return f"❌ 失败: {e}"
    raw = str(resp)
    _LAST_RECEIPT["raw"] = raw

    for literal in forbid:
        if literal in raw:
            return (f"❌ 失败: 回执里出现了字面量 {literal} —— 服务端没认这条码、"
                    f"已把整段当正文发出；回执: {_last_receipt()}")
    if isinstance(resp, dict):
        retcode = resp.get("retcode", resp.get("ret_code"))
        status = resp.get("status")
        if isinstance(retcode, int) and retcode != 0:
            return f"❌ 失败: 回执 retcode={retcode} status={status} 回执: {_last_receipt()}"
        if isinstance(status, str) and status.lower() not in ("ok", "async", "accepted"):
            return f"❌ 失败: 回执 status={status} 回执: {_last_receipt()}"
    return "✅ 通过"


def _trigger_msg_id(event) -> str:
    """从触发事件中提取虚拟 message_id 用于 reply 测试"""
    return str(getattr(event, "message_id", ""))


# ---------- 测试用例 ----------


async def test_safe_fixes(bot, event):
    """测试安全修复 (8项)"""

    # 1. [CQ:active] 在私聊中生效
    r = await send_test(bot, event, "private",
        f"{_cq('active')}这是一条带 active 标记的私聊消息", "1")
    result.add("安全修复", "[CQ:active] 私聊主动推送", r)

    # 2. send_private_msg_wakeup 文件 key（仅文本，避免文件下载超时阻塞）
    r = await send_test(bot, event, "wakeup",
        "召回文本测试（文件 key 请手动验证 Gensokyo 日志）",
        "2")
    # 注：失败若携带 40034122（召回区间上限）由 ENV_LIMIT_RULES 自动归入 ⚠️ 环境受限；
    #     其余错误码一律按 ❌ 回归失败计，避免把真回归也吞成「环境问题」。
    result.add("安全修复", "send_private_msg_wakeup 文件 key", r)

    # 3. send_private_msg keyMap embed
    r = await send_test(bot, event, "private",
        "embed keyMap 检查（请在 Gensokyo 日志中确认无 'Unhandled' 警告）", "3")
    result.add("安全修复", "send_private_msg keyMap embed", r)

    # 4. [CQ:reply] 在消息段模式无重复（数组段格式）
    reply_id = _trigger_msg_id(event)
    r = await send_test(bot, event, "group",
        [_reply(reply_id), _text("数组段 reply 测试（日志不应有 reply_msg_id 重复警告）")],
        "4")
    result.add("安全修复", "[CQ:reply] 段模式无重复", r,
               "" if reply_id else "event 无 message_id，引用 id 为空")

    # 5. [CQ:reply] 在私聊图文混合消息中（msg_type=7 富媒体reply，gsk应正确处理私聊msg_id）
    reply_id2 = _trigger_msg_id(event)
    r = await send_test(bot, event, "private",
        [_reply(reply_id2), _text("图文混合 reply 测试（图片+文字+引用）"),
         _image("https://picsum.photos/200")],
        "5")
    result.add("安全修复", "[CQ:reply] 私聊图文混合", r,
               "" if reply_id2 else "event 无 message_id，引用 id 为空")

    # 6. 私聊遍历跳过控制型 key
    r = await send_test(bot, event, "private",
        f"{_cq('active')}控制型 key 跳过测试（不应发送空消息）", "6")
    result.add("安全修复", "私聊遍历跳过控制型 key", r)

    # 7. 群聊遍历跳过控制型 key
    r = await send_test(bot, event, "group",
        f"{_cq('active')}控制型 key 跳过测试（不应发送空消息）", "7")
    result.add("安全修复", "群聊遍历跳过控制型 key", r)

    # 8. ProcessCQActive/ProcessCQFile 无重复调用（观察日志）
    # 注：文件 URL 见 TEST_FILE_URL（国内外均可直连的小文本文件），
    #     原 example.com / github raw 两代都是假失败来源。
    r = await send_test(bot, event, "group",
        f"{_cq('active')}{_cq('file', file=_test_file_url())}重复调用测试（日志不应有重复处理）",
        "8")
    result.add("安全修复", "ProcessCQActive/File 无重复调用", r)


async def test_caution_fixes(bot, event):
    """测试需谨慎修复 (4项)"""

    # 获取触发者的虚拟 ID 用于头像测试
    trigger_user_id = str(getattr(event, "user_id", "10001"))

    # 1. 消息段模式 video
    r = await send_test(bot, event, "group",
        [_text("段模式视频测试："), _video("https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/720/Big_Buck_Bunny_720_10s_1MB.mp4")],
        "1")
    result.add("需谨慎修复", "消息段模式 video", r)

    # 2. 消息段模式 record（本地语音文件）
    # 注：需自备语音文件——默认取运行目录 data/voice/voice.mp3（与 CQ-file 插件的 data/ 约定一致），
    #     缺失时报错属预期，放置文件后重跑即可通过。
    voice_path = (Path.cwd() / "data" / "voice" / "voice.mp3").as_posix()
    r = await send_test(bot, event, "group",
        [_text("段模式语音测试："), _record(voice_path)],
        "2")
    result.add("需谨慎修复", "消息段模式 record", r,
               "默认取 data/voice/voice.mp3，缺失时报错属预期",
               env_hint="本机缺 data/voice/voice.mp3 或服务端缺 ffmpeg/pts（silk 语音非回归）")

    # 3. 私聊纯文本 [CQ:markdown]
    r = await send_test(bot, event, "private",
        f"{_cq('markdown', data='{\"content\":\"这是 **Markdown** 测试消息\"}')}附带文本",
        "3")
    result.add("需谨慎修复", "私聊纯文本 [CQ:markdown]", r)

    # 4. 消息段模式 avatar（使用触发者头像）
    r = await send_test(bot, event, "group",
        [_text("头像测试："), _avatar(trigger_user_id)],
        "4")
    result.add("需谨慎修复", "消息段模式 avatar", r)


async def test_group_features(bot, event):
    """测试群聊扩展能力 (6项) — gsk 011 后保留能力"""

    # 1. 群聊卡片消息（msg_type=8）
    # 载荷按官方 [CQ:card] 标准构造：Go 侧组装只识别 title/desc/pic/url 四键
    # （docs/cq码/扩展CQ码/扩展cq码-cq-card.md、handlers/outbound_bridge.go applyGroupCard）。
    # title 必填 1~50 字符、desc 必填 1~200 字符（对应官方 content.title/description），
    # pic/url 必填 ≤1024 字节（缺失时卡片被丢弃）。
    # 旧载荷缺 desc 且带畸形键 " thumbnail"（前导空格）、无效键 prompt，整条回 1400。
    card_json = json.dumps({
        "title": "卡片测试",
        "desc": "这是一条来自自动测试的图文卡片消息（title/desc/pic/url 官方四字段）",
        "pic": CARD_TEST_PIC_URL,
        "url": "https://github.com/Te-River/Gensokyo-NewQQ",
    }, ensure_ascii=False)
    r = await send_test(bot, event, "card",
        _cq("card", data=card_json),
        "1")
    result.add("群聊扩展", "群聊卡片消息 msg_type=8", r,
               "纯卡片单独成条：拼接正文会被卡片路径清空（outbound_bridge content 置空）")
    # 注：卡片载荷非法（1400）属真回归，不设 env_hint，必须计入 ❌。

    # 2. 私聊输入状态（msg_type=6；参数格式 type=数字,second=数字，与 inputNotifyPattern 匹配）
    # 依据 GSK「必须单独成条」拦截规则（Refactor gensokyo-runtime deferred.rs compose_input_notify：
    # msg_type=6 不承载正文/媒体/markdown/卡片/键盘/音乐，混发直接报错），
    # 此处只发纯 CQ 码、不拼接任何中文尾巴。
    r = await send_test(bot, event, "input_notify",
        _cq("input_notify", type="1", second="60"),
        "2")
    result.add("群聊扩展", "私聊输入状态 msg_type=6", r,
               "纯 CQ 码单独成条（规避 msg_type=6 混发正文拦截）")

    # 3. 私聊流式消息（type=start）
    # 载荷形态见文件头「[CQ:stream] 载荷形态」一节：必须是
    #   [CQ:stream,type:start,qq:<虚拟号>]（冒号分隔，start 必须带 qq）。
    # 旧载荷 [CQ:stream,type=start,data={"content":"…"}] 两侧实现都不认
    # （Go handlers/cqcode.go:41、Rust outbound.rs stream_from_segment），
    # 整段字面量会被当正文发给用户，而回执 retcode=0 —— 所以断言升级成三条：
    #   ① 载荷形态本地合法；② 回执成功；③ 回执里没有字面量 [CQ:stream。
    stream_qq = str(getattr(event, "user_id", "") or "10001")
    stream_payload = _stream_cq("start", stream_qq)
    stream_payload_error = _stream_payload_error(stream_payload)
    if stream_payload_error:
        result.add("群聊扩展", "私聊流式消息 type=start",
                   f"❌ 失败: 载荷形态非法 —— {stream_payload_error}",
                   f"载荷: {stream_payload}")
    else:
        r = await send_test(bot, event, "stream",
            f"{stream_payload}私聊流式消息测试", "3",
            forbid=(STREAM_LITERAL,))
        receipt = _last_receipt(160)
        zero_id = ""
        if re.search(r'"message_id"\s*:\s*"?0"?', receipt):
            zero_id = ("；注意回执 message_id=0（Go 降级路径 = SSE 上游没返回 id，"
                       "查日志「[CQ:stream] 首片发送失败」）")
        result.add("群聊扩展", "私聊流式消息 type=start", r,
                   f"载荷: {stream_payload}（start 必须带 qq）"
                   f" | 断言: 载荷合法 + 回执成功 + 回执无字面量 {STREAM_LITERAL}"
                   f" | 回执: {receipt}{zero_id}"
                   f" | 确认方法: 日志应有「[CQ:stream] 首片发送成功」")

    # 4. 群聊文件消息段
    # 注：同 TEST_FILE_URL，国内外均可直连的小文本文件，可按需替换。
    r = await send_test(bot, event, "group",
        [_text("文件测试："), _file(_test_file_url(), TEST_FILE_NAME)],
        "4")
    result.add("群聊扩展", "群聊文件消息段", r)

    # 5. 群聊 @消息段
    trigger_user_id = str(getattr(event, "user_id", "10001"))
    r = await send_test(bot, event, "group",
        [_at(trigger_user_id), _text(" 群聊 @ 消息段测试")],
        "5")
    result.add("群聊扩展", "群聊 @ 消息段", r)

    # 6. 群聊图文混合（含本地图片占位）
    r = await send_test(bot, event, "group",
        [_text("混合消息测试："), _image("https://picsum.photos/200"),
         _text(" 文字+图片混合")],
        "6")
    result.add("群聊扩展", "群聊图文混合段", r)


async def test_high_risk_fixes(bot, event):
    """测试高风险修复 (2项)"""

    # 1. 图文混合消息（msg_type=7 富媒体）
    r = await send_test(bot, event, "group",
        [_text("图文混合测试："), _image("https://picsum.photos/200"),
         _text("（应作为富媒体 msg_type=7 发送）")],
        "1")
    result.add("高风险修复", "图文混合富媒体", r)

    # 2. 群聊 Markdown（msg_type=2）
    r = await send_test(bot, event, "group",
        f"{_cq('markdown', data='{\"content\":\"## 群聊 Markdown 测试\\n这是一条来自自动测试的 Markdown 消息\"}')}群聊 Markdown 测试",
        "2")
    result.add("高风险修复", "群聊 Markdown 消息", r)


async def test_new_apis(bot, event):
    """测试新增/Phase 2 API (9项) — 只读为主；撤回幂等仅撤回本 Bot 本轮发出的测试消息"""

    # 测试目标群（触发群优先，私聊触发时回退配置的群号）
    gid = str(getattr(event, "group_id", "") or "")
    if not gid:
        gid = str(plugin_config.gensokyo_test_group_id or "")
    uid = str(plugin_config.gensokyo_test_user_id or getattr(event, "user_id", ""))

    # suggest_prompt 合法路径（C2C 扩展参数，官方 2026-12-18；不依赖群上下文，
    #    群聊/私聊触发均可）。wire 名 suggest_prompt（单数）；违规校验见下一项。
    try:
        r = await bot.call_api("send_private_msg", user_id=uid,
                               message="suggest_prompt 自动建议测试",
                               suggest_prompt=["第一条建议", "第二条建议", "第三条建议"])
        result.add("新增API", "send_private_msg suggest_prompt（合法 3 条）", "✅ 通过",
                   f"回执成功: {str(r)[:60]} | 人工确认方法：客户端应收到 suggest 建议；"
                   f"流式终片 InputState=20 携带形态待联调抓包确认（回执不反映是否真实下发）")
    except Exception as e:
        result.add("新增API", "send_private_msg suggest_prompt（合法 3 条）", f"❌ 失败: {e}")

    # suggest_prompt 违规拒绝（>3 条 → 1400，仓库预校验、不触碰上游、不投递）
    #    旧构建（PR #77 未合并）不校验该参数：未拒绝属预期，明细已标注。
    try:
        await bot.call_api("send_private_msg", user_id=uid,
                           message="suggest_prompt 超限测试",
                           suggest_prompt=["一", "二", "三", "四"])
        result.add("新增API", "suggest_prompt 违规拒绝（>3 条→1400）",
                   "❌ 失败: 超限未被拒绝（回执成功）",
                   "应回 1400 且不投递；需 Phase 2 构建（主仓 PR #77 未合并），旧构建忽略该参数属预期")
    except Exception as e:
        if "1400" in str(e):
            result.add("新增API", "suggest_prompt 违规拒绝（>3 条→1400）", "✅ 通过",
                       f"按契约拒绝（未触碰上游）: {str(e)[:60]}")
        else:
            result.add("新增API", "suggest_prompt 违规拒绝（>3 条→1400）", f"❌ 失败: {e}",
                       "应为 1400 参数校验失败")

    # 私聊触发且未配置群号：群级 API 全部跳过，不发起任何 call_api
    if not gid:
        skip_detail = "群级 API 需在群聊触发，或配置 gensokyo_test_group_id"
        result.add("新增API", "get_group_member_list", "⏭️ 跳过", skip_detail)
        result.add("新增API", "get_group_member_info", "⏭️ 跳过", skip_detail)
        result.add("新增API", "get_group_member_blacklist", "⏭️ 跳过", skip_detail)
        result.add("新增API", "get_custom_menu", "⏭️ 跳过", skip_detail)
        result.add("新增API", "get_panel_list", "⏭️ 跳过", skip_detail)
        result.add("新增API", "get_group_announces", "⏭️ 跳过", skip_detail)
        result.add("新增API", "撤回幂等（40064009/40064010→retcode 0）", "⏭️ 跳过", skip_detail)
        return

    # 1. 获取群成员列表
    try:
        r = await bot.call_api("get_group_member_list", group_id=gid)
        members = r.get("data", r) if isinstance(r, dict) else r
        result.add("新增API", "get_group_member_list", "✅ 通过",
                   f"成员数: {len(members)} | {str(r)[:60]}")
    except Exception as e:
        result.add("新增API", "get_group_member_list", f"❌ 失败: {e}")

    # 2. 获取群成员信息
    try:
        r = await bot.call_api("get_group_member_info", group_id=gid, user_id=uid)
        info = r if isinstance(r, dict) else {}
        nick = info.get("nickname", "?")
        role = info.get("role", "?")
        result.add("新增API", "get_group_member_info", "✅ 通过",
                   f"nickname: {nick} | role: {role} | {str(r)[:60]}")
    except Exception as e:
        result.add("新增API", "get_group_member_info", f"❌ 失败: {e}")

    # 3. 获取群黑名单列表（未内邀 bot 会报 11253 类错误，❌ 属预期）
    try:
        r = await bot.call_api("get_group_member_blacklist", group_id=gid, limit=20)
        items = r.get("data", r) if isinstance(r, dict) else r
        result.add("新增API", "get_group_member_blacklist", "✅ 通过",
                   f"条目数: {len(items)} | {str(r)[:60]}")
    except Exception as e:
        result.add("新增API", "get_group_member_blacklist", f"❌ 失败: {e}",
                   "未内邀属预期",
                   env_hint="上游 11253：应用无该接口访问权限（bot 未内邀）")

    # 4. 获取自定义菜单
    try:
        r = await bot.call_api("get_custom_menu")
        info = r if isinstance(r, dict) else {}
        menu_state = "空" if not info.get("menu") else "非空"
        version = info.get("version", "?")
        result.add("新增API", "get_custom_menu", "✅ 通过",
                   f"version: {version} | menu: {menu_state} | {str(r)[:60]}")
    except Exception as e:
        result.add("新增API", "get_custom_menu", f"❌ 失败: {e}")

    # 5. 获取指令面板列表（未内邀 bot 会报错，❌ 属预期）
    try:
        r = await bot.call_api("get_panel_list", scope="group")
        records = r.get("records", r.get("data", r)) if isinstance(r, dict) else r
        result.add("新增API", "get_panel_list", "✅ 通过",
                   f"records 数: {len(records)} | {str(r)[:60]}")
    except Exception as e:
        result.add("新增API", "get_panel_list", f"❌ 失败: {e}", "未内邀属预期",
                   env_hint="上游 11253：应用无该接口访问权限（bot 未内邀）")

    # 6. get_group_announces（Phase 2，只读；11253 = 仅白名单机器人，❌ 归 ⚠️）
    try:
        r = await bot.call_api("get_group_announces", group_id=gid, limit=10)
        data = r if isinstance(r, dict) else {}
        announces = data.get("announces") or []
        next_cursor = data.get("next_cursor") or ""
        result.add("新增API", "get_group_announces", "✅ 通过",
                   f"公告数: {len(announces)} | next_cursor: "
                   f"{'空（无更多）' if not next_cursor else next_cursor[:12] + '…'}"
                   f" | {str(r)[:60]} | 官方结构与 cursor 格式待联调确认")
    except Exception as e:
        result.add("新增API", "get_group_announces", f"❌ 失败: {e}", "未内邀/非白名单属预期",
                   env_hint="上游 11253：应用无该接口访问权限（仅白名单机器人）；或旧构建无此 action（PR #77 未合并）")

    # 7. 撤回幂等（官方 2026-12）：40064009（被他人撤回）/ 40064010（被本 Bot 撤回）
    #    → 幂等成功 retcode 0（原失败回执）。只撤回本用例刚发的测试消息（Bot 自身），
    #    无副作用；旧构建第二次撤回回失败回执 = 回归信号（需 Phase 2 构建）。
    idem_name = "撤回幂等（40064009/40064010→retcode 0）"
    mid = ""
    try:
        r = await bot.call_api("send_group_msg", group_id=gid,
                               message="撤回幂等测试消息（将被自动撤回）")
        if isinstance(r, dict):
            # 兼容完整信封与 data 段两种结构（主仓回执信封 message_id 嵌在 data 内）；
            # 实际结构待活体探针确认
            mid = str(r.get("message_id") or (r.get("data") or {}).get("message_id") or "")
        else:
            m = re.search(r"""['"]message_id['"]\s*:\s*['"]?(\d+)""", str(r))
            mid = m.group(1) if m else ""
    except Exception as e:
        result.add("新增API", idem_name, f"❌ 失败: {e}", "前置发送失败，无法验证幂等")
    if mid:
        try:
            await bot.call_api("delete_group_msg", group_id=gid, message_id=mid)
        except Exception as e:
            result.add("新增API", idem_name, f"❌ 失败: {e}",
                       "第一次撤回应成功（新发消息；若 40064004 超时限属消息过期）")
        else:
            try:
                await bot.call_api("delete_group_msg", group_id=gid, message_id=mid)
                result.add("新增API", idem_name, "✅ 通过",
                           f"对同一消息（msg_id={mid}）第二次撤回仍获成功回执 —— 40064010 幂等语义生效")
            except Exception as e:
                result.add("新增API", idem_name, f"❌ 失败: {e}",
                           "第二次撤回应回幂等成功 retcode 0；旧构建（PR #77 未合并）回失败回执属预期")


async def test_new_cq_codes(bot, event):
    """测试新增 CQ 码能力 (6项) — @全体会真实提醒全员（QQ 侧每群每天 1 次），其余无破坏性"""

    # 1. 嵌套 markdown 段（md-only 段数组，md gate 修复回归测试）
    md_content = "### 一键测试 md-only 段\n> 若看到此消息则 md gate 修复生效"
    md_seg = _markdown({"data": {"markdown": {"content": md_content}}})
    r = await send_test(bot, event, "group", [md_seg], "1")
    result.add("新增CQ码", "嵌套 markdown 段（md-only 段数组）", r,
               "需 Gensokyo ≥ 39f5d2d")

    # 2. [CQ:group_info] 内容展开
    r = await send_test(bot, event, "group",
        "[CQ:group_info,field=member_count] 一键测试", "2")
    result.add("新增CQ码", "[CQ:group_info] 内容展开", r,
               "cq_parse_mode=new 时展开为成员数；legacy/shadow 原文发出属预期")

    # 3. [CQ:set_group,action=kick] 参数缺失防误触路径（不带 user_id）
    r = await send_test(bot, event, "group",
        "[CQ:set_group,action=kick]", "3")
    result.add("新增CQ码", "[CQ:set_group,action=kick] 参数缺失防误触", r,
               "仅验证解析路径，不真踢人；参数缺失时 CQ 码保留原文/无副作用")

    # 4. [CQ:set_group,action=blacklist_add] 无参防误触（不带 user_ids）
    r = await send_test(bot, event, "group",
        "[CQ:set_group,action=blacklist_add]", "4")
    result.add("新增CQ码", "[CQ:set_group,action=blacklist_add] 无参防误触", r,
               "仅验证解析路径，不真拉黑；参数缺失时无副作用")

    # 5. [CQ:at,qq=all] @全体（官方 2026-12-11 新增）：群聊渲染 <qqbot-at-everyone />
    #    （CQ 文本 + Markdown 全路径）；C2C 剥离不产出。QQ 侧约束（发送者需群管理员、
    #    每群每天 1 次）仓库不校验，真实渲染与限额待联调确认；本用例会消耗当日配额。
    # forbid 检查防止假成功（仿流式用例先例）：旧构建不产出 <qqbot-at-everyone /> 时，
    # 回执若带出 [CQ:at,qq=all] 字面量即判 ❌，不被「回执成功」掩盖
    r = await send_test(bot, event, "group",
        "[CQ:at,qq=all] @全体渲染测试", "5",
        forbid=("[CQ:at,qq=all]",))
    result.add("新增CQ码", "[CQ:at,qq=all] @全体渲染", r,
               "回执成功不证明渲染生效：人工确认方法——群成员应看到官方 @全体成员 标签"
               "（<qqbot-at-everyone /> 渲染）；消息中出现 [CQ:at,qq=all] 字面量则解析失败"
               "（本用例已内置该字面量 forbid 检查）；需 Phase 2 构建（主仓 PR #77 未合并）",
               env_hint="QQ 平台约束：@全体需发送者群管理员且每群每天 1 次（拒绝码待联调）；或私聊触发未配 gensokyo_test_group_id")

    # 6. 单聊卡片 msg_type=8（官方 2026-10-28 起 C2C 支持，tuwen 字段与群聊逐字段一致）
    #    纯卡片独立成条；内联转换 / wakeup 卡 / markdown+卡片补发见 CQ-card 插件私聊分支。
    card_json_c2c = json.dumps({
        "title": "单聊卡片测试",
        "desc": "这是一条来自 C2C 自动测试的图文卡片消息（msg_type=8，官方 2026-10-28 起支持单聊）",
        "pic": CARD_TEST_PIC_URL,
        "url": "https://github.com/Te-River/Gensokyo-NewQQ",
    }, ensure_ascii=False)
    r = await send_test(bot, event, "private",
        _cq("card", data=card_json_c2c), "6")
    result.add("新增CQ码", "单聊卡片消息 msg_type=8（纯卡）", r,
               "回执成功不证明卡片已按 msg_type=8 下发：人工确认方法——私聊应收到独立卡片消息；"
               "字段长度约束（title 1~50 / desc 1~200 / pic_url、url https≤1024）为平台校验"
               "（超长回 1400、Go 侧不预校验，区别于仓库预校验）；需 Phase 2 构建")


async def test_new_events(bot, event):
    """官方 2026-12 新增入站事件 (4项) — 插件侧只能观测、不能主动触发：
    均需群设置变更/平台推送，不硬造触发路径，一律 ⏭️（按环境受限处理）；
    观测方式 = Gensokyo 日志「[观测]」行。后三项需 text_intent 手动开启。"""

    result.add("新增事件", "GROUP_BOT_RECV_SCOPE_CHANGE", "⏭️ 跳过",
               "入站事件：群「接收消息范围」设置变更（all/only_mention/mention_and_context，"
               "方向由 previous_recv_msg_setting 表达）触发；官方 2026-12-18 合并 "
               "GROUP_MSG_RECEIVE/GROUP_MSG_REJECT（旧两事件保留为兼容回退）；"
               "观测 = Gensokyo 日志 [观测] 行；真实投递与双推观测待联调确认")
    result.add("新增事件", "GROUP_BOT_PROACTIVE_MSG_CHANGE", "⏭️ 跳过",
               "入站事件：机器人主动推送开关变更（allow_proactive_msg/previous）触发；"
               "需 text_intent 手动开启；观测 = Gensokyo 日志")
    result.add("新增事件", "GROUP_MEMBER_ROLE_CHANGE", "⏭️ 跳过",
               "入站事件：群内成员角色变更（member_openid 非 bot_openid；"
               "member_role=member/admin/owner；含 admin_permissions[]）触发；"
               "需群设置实际调整角色；观测 = Gensokyo 日志")
    result.add("新增事件", "GROUP_BOT_PERMISSION_CHANGE", "⏭️ 跳过",
               "入站事件：机器人管理员权限变更（changes[]：permission="
               "remove_member/recall_others_message/at_all_members + enabled）触发；"
               "需群主在群设置调整 bot 权限；观测 = Gensokyo 日志")


async def test_destructive_skipped(bot, event):
    """破坏性操作不自动执行，仅输出手动验证指引 (3项)"""

    result.add("破坏性操作", "真实踢人 / 拉黑", "⏭️ 跳过",
               "请用单独指令手动验证：「踢人API测试」/「黑名单操作API测试」")
    result.add("破坏性操作", "面板创建 / 删除", "⏭️ 跳过",
               "请用单独指令手动验证：「面板创建」/「面板删除」")
    result.add("破坏性操作", "菜单设置", "⏭️ 跳过",
               "请用单独指令手动验证：「菜单设置」")


# ---------- 主入口 ----------


@auto_test.handle()
async def handle_auto_test(bot, event: Event, matcher: Matcher):
    """处理自动测试命令"""
    global result
    result = TestResult()

    sender_id = getattr(event, "user_id", "unknown")
    group_id = getattr(event, "group_id", None)
    msg_type = "group" if group_id else "private"

    await matcher.send(
        f"Gensokyo CQ 码自动测试启动...\n"
        f"载荷: {_payload_tag()}\n"
        f"{_encoding_brief()}\n"
        f"stream 载荷: {_stream_cq('start', '<虚拟号>')}（start 必须带 qq）\n"
        f"触发者: {sender_id}\n"
        f"场景: {msg_type}\n"
        f"群号: {group_id}\n"
        f"共 42 项测试（安全8 + 需谨慎4 + 群聊扩展6 + 高风险2"
        f" + 新增API9 + 新增CQ6 + 新增事件4 + 破坏性跳过3）\n"
        f"Phase 2 新增项（群公告/suggest_prompt/@全体/单聊卡片/撤回幂等/新事件观测）"
        f"面向主仓 PR #77（未合并）行为，旧构建下相关项 ❌/⚠️ 属预期；"
        f"部分新增项在旧构建下可能显示 ✅（回执不反映渲染/下发），以人工与联调确认为准。\n"
        f"若「载荷」里的 sha1/路径与仓库最新文件不一致，说明 bot 仍是旧载荷，"
        f"请重载/重启 nonebot 后重跑。\n"
        f"请稍候，消息将陆续发送..."
    )

    # 依次执行八组测试，每组间等待 2 秒
    await test_safe_fixes(bot, event)
    await asyncio.sleep(2)

    await test_caution_fixes(bot, event)
    await asyncio.sleep(2)

    await test_group_features(bot, event)
    await asyncio.sleep(2)

    await test_high_risk_fixes(bot, event)
    await asyncio.sleep(2)

    await test_new_apis(bot, event)
    await asyncio.sleep(2)

    await test_new_cq_codes(bot, event)
    await asyncio.sleep(2)

    await test_new_events(bot, event)
    await asyncio.sleep(2)

    await test_destructive_skipped(bot, event)

    # 发送报告
    report = result.summary()
    await matcher.finish(report)
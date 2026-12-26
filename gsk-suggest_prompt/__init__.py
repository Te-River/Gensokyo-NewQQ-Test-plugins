"""
send_private_msg suggest_prompt 自动建议测试插件（Phase 2，官方 2026-12-18）

触发指令：suggest测试（仅超级用户；群聊/私聊触发均可，消息一律发给触发者）
功能：测试 send_private_msg 新可选参数 suggest_prompt（字符串数组，wire 名
为单数 suggest_prompt，经官方核验）。

契约（主仓 handlers/send_private_msg.go mapSuggestPrompts + docs/本版新增功能.md）：
- 校验：≤3 条、每条 ≤20 Unicode 码点、非空/非纯空白；违规回 retcode:1400 回执
  （仓库预校验，不触碰上游、不投递消息）。官方说法「20 汉字」vs 仓库实现
  Unicode 码点的差异待联调确认。
- 适用路径：文本 / Markdown / 流式。流式仅终片携带（InputState=20）且不再发 10
  （官方说法「仅 20 可携带」；**20 片形态待联调抓包确认**——本插件按写约时的说明标注）。
- 边界：send_private_msg_wakeup 路径不携带（范围外）；文本 + [CQ:card] 转
  MsgType=8 时不附（防官方 40061001 拒整条）。这两条是 wire 层行为，插件侧
  无法直接断言「没带」，只在报告里列契约、待联调抓包。

用法（群聊或私聊触发）：
  suggest测试              → 依次跑全部 6 个用例（3 合法 + 3 违规）
  suggest测试 文本         → 合法文本路径（3 条短建议）
  suggest测试 超限         → 违规：4 条 → 预期 1400 拒绝
  suggest测试 超长         → 违规：单条 21 码点 → 预期 1400 拒绝
  suggest测试 空白         → 违规：单条纯空白 → 预期 1400 拒绝
  suggest测试 markdown     → 合法 Markdown 路径
  suggest测试 流式         → 流式路径（start→finish，suggest 应随终片 InputState=20）
"""

import json

from nonebot import on_command
from nonebot.adapters.onebot.v11 import Bot, Event, Message
from nonebot.params import CommandArg
from nonebot.permission import SUPERUSER

suggest_test = on_command("suggest测试", permission=SUPERUSER, priority=5)

_VALID = ["第一条建议", "第二条建议", "第三条建议"]
_TO_MANY = ["一", "二", "三", "四"]
_TO_LONG = ["超" * 21]  # 21 个 Unicode 码点，超官方上限 20
_BLANK = ["   "]
_MD_DATA = json.dumps(
    {"content": "## suggest_prompt Markdown 路径测试\n\n- 本条为带自动建议的 **Markdown** 消息"},
    ensure_ascii=False,
)


async def _send(bot: Bot, user_id: str, message: str, prompts=None):
    params = {"user_id": user_id, "message": message}
    if prompts is not None:
        params["suggest_prompt"] = prompts
    return await bot.call_api("send_private_msg", **params)


async def _reject_case(bot: Bot, user_id: str, prompts, label: str) -> str:
    """违规用例：预期 1400 拒绝（不触碰上游、不投递消息）。"""
    try:
        await _send(bot, user_id, f"suggest_prompt 违规测试（{label}）", prompts)
        return f"❌ 违规·{label}：未被拒绝（回执成功）—— 应回 1400；需 Phase 2 构建（主仓 PR #77 未合并），旧构建不校验该参数属预期"
    except Exception as e:
        if "1400" in str(e):
            return f"✅ 违规·{label}：按契约拒绝（1400，仓库预校验、未触碰上游）"
        return f"❌ 违规·{label}：被拒但回执非 1400：{e}"


@suggest_test.handle()
async def handle_suggest_test(bot: Bot, event: Event, args: Message = CommandArg()):
    arg = args.extract_plain_text().strip()
    user_id = str(getattr(event, "user_id", ""))
    lines = [f"suggest_prompt 自动建议测试 → 目标 {user_id}"]

    async def case_text():
        try:
            r = await _send(bot, user_id, "suggest_prompt 文本路径测试", _VALID)
            lines.append(f"✅ 合法·文本路径（3 条）：回执成功 {str(r)[:50]}")
        except Exception as e:
            lines.append(f"❌ 合法·文本路径失败：{e}")

    async def case_over():
        lines.append(await _reject_case(bot, user_id, _TO_MANY, "超限（4 条）"))

    async def case_long():
        lines.append(await _reject_case(bot, user_id, _TO_LONG, "超长（单条 21 码点）"))

    async def case_blank():
        lines.append(await _reject_case(bot, user_id, _BLANK, "空白（单条纯空白）"))

    async def case_markdown():
        try:
            r = await _send(bot, user_id, f"[CQ:markdown,data={_MD_DATA}]", _VALID)
            lines.append(f"✅ 合法·Markdown 路径：回执成功 {str(r)[:50]}")
        except Exception as e:
            lines.append(f"❌ 合法·Markdown 路径失败：{e}")

    async def case_stream():
        # 流式：start 不带 suggest，finish 携带 —— 服务端应把 suggest 挂在终片
        # （InputState=20）且不再发 10；20 片形态待联调抓包确认。
        try:
            await bot.call_api(
                "send_private_msg", user_id=user_id,
                message=f"[CQ:stream,type:start,qq:{user_id}]流式 suggest 测试（开始）",
            )
            r = await _send(
                bot, user_id,
                f"[CQ:stream,type:finish,qq:{user_id}]流式 suggest 测试（完整）", _VALID,
            )
            lines.append(
                f"✅ 合法·流式路径：start+finish 回执成功 {str(r)[:50]}"
                " | suggest 应随终片 InputState=20 携带且不再发 10（官方说法；20 片形态待联调抓包）"
            )
        except Exception as e:
            lines.append(f"❌ 合法·流式路径失败：{e}")

    cases = {
        "文本": case_text, "超限": case_over, "超长": case_long,
        "空白": case_blank, "markdown": case_markdown, "流式": case_stream,
    }
    if arg and arg in cases:
        await cases[arg]()
    else:
        for fn in cases.values():
            await fn()

    lines.append(
        "契约备注：wakeup 路径不携带 suggest_prompt；文本+[CQ:card] 转 MsgType=8 时不附"
        "（wire 层行为，插件无法直接断言，待联调抓包）；官方「20 汉字」vs 仓库"
        " Unicode 码点计数差异待联调确认。"
    )
    await suggest_test.finish("\n".join(lines))
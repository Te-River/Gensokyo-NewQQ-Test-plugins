"""
set_group_kick 测试插件

触发指令：踢人API测试
功能：调用 Gensokyo 扩展 API set_group_kick 批量移出群成员
（官方 batch_remove_members，单批 ≤20，请求体仅 member_openids）。

参数：
- group_id 必填（当前群，自动获取）
- user_ids 必填（@某人 或直接 user_id，一个或多个成员，可混用；超 20 服务端截断并警告）

用法（群聊触发）：
  踢人API测试 @某人             → 踢出单个成员（可多个 @）
  踢人API测试 @某人 @某人2      → 批量踢出
  踢人API测试 111 222           → 批量踢出（直接 user_id，也可与 @ 混用）

2026-12 变更：add_blacklist 参数已随官方接口移除——传入时服务端 warn 忽略，
响应不再含 add_to_member_blacklist_fail_openids。「移出并拉黑」请先踢人，
再走「黑名单操作API测试」（set_group_member_blacklist）。
"""

from nonebot import on_command
from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent, Message
from nonebot.params import CommandArg

kick_api_test = on_command("踢人API测试", priority=5)


def mask_id(value) -> str:
    """长 ID（OpenID/虚拟ID）脱敏：保留前 4 后 4，中间掩码。"""
    s = str(value)
    if len(s) <= 8:
        return s
    return f"{s[:4]}***{s[-4:]}"


@kick_api_test.handle()
async def handle_kick_api_test(
    bot: Bot, event: GroupMessageEvent, args: Message = CommandArg()
) -> None:
    parts = [p for p in args.extract_plain_text().strip().split() if p]
    # at 段 qq=虚拟 ID（Gensokyo 入站映射），与直输 user_id 同一 ID 空间
    at_ids = [str(seg.data.get("qq", "")) for seg in args if seg.type == "at"]
    if not parts and not at_ids:
        await kick_api_test.finish("用法：踢人API测试 @某人 [@某人2 …]（也支持直接 user_id）")
    blacklist_word = "拉黑" in parts
    user_ids = [p for p in parts if p != "拉黑"] + at_ids

    try:
        result = await bot.call_api(
            "set_group_kick",
            group_id=str(event.group_id),
            user_ids=user_ids,
        )
    except Exception as e:
        await kick_api_test.finish(f"❌ 踢人失败：{e}")

    lines = ["✅ 已提交踢人"]
    lines.append(f"· remove_members_result：{result.get('remove_members_result')}")
    kicked = result.get("kicked") or []
    if kicked:
        lines.append(f"· 已踢出：{'、'.join(mask_id(u) for u in kicked)}")
    if blacklist_word:
        lines.append("· 提示：「拉黑」已忽略——add_blacklist 已随官方接口移除（2026-12），"
                     "响应不再含 add_to_member_blacklist_fail_openids；拉黑请用「黑名单操作API测试」")
    await kick_api_test.finish("\n".join(lines))

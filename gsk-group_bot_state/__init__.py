"""
get_group_bot_state 测试插件

触发指令：群状态
功能：调用 Gensokyo 扩展 API get_group_bot_state 获取机器人在群内状态。

Phase 2（2026-12）：响应新增 admin_permissions —— 机器人管理员权限，
官方固定 3 项 remove_member / recall_others_message / at_all_members，
每项含 group_authorized（群主授权状态）。旧构建缺该字段，报告会明确标注。
"""

from nonebot import on_command
from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent

bot_state_test = on_command("群状态", priority=5)


@bot_state_test.handle()
async def handle_bot_state_test(bot: Bot, event: GroupMessageEvent):
    try:
        result = await bot.call_api("get_group_bot_state", group_id=str(event.group_id))
    except Exception as e:
        await bot_state_test.finish(f"调用失败：{e}")

    lines = [f"机器人群状态：{result}"]
    perms = result.get("admin_permissions") if isinstance(result, dict) else None
    if perms is None:
        lines.append(
            "· admin_permissions：缺失 —— 需 Gensokyo Phase 2 构建"
            "（官方固定 3 项 remove_member/recall_others_message/at_all_members，含群主授权状态）"
        )
    else:
        items = "、".join(
            f"{p.get('permission', '?')}（群主授权：{'是' if p.get('group_authorized') else '否'}）"
            for p in perms
        )
        lines.append(f"· admin_permissions（{len(perms)} 项，官方固定 3 项）：{items}")
    await bot_state_test.finish("\n".join(lines))
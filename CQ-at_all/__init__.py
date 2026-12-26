"""
[CQ:at,qq=all] @全体 测试插件（官方 2026-12-11 新增）

触发指令：at全体（仅超级用户——@全体会真实提醒全员并消耗每群每天 1 次配额）
功能：测试出站 [CQ:at,qq=all] 的渲染行为：
- 群聊：渲染为 <qqbot-at-everyone />（CQ 文本 + Markdown 全路径，
  主仓 handlers/message_parser.go 的 cqAtAllRe）；
- 私聊（C2C）：剥离不产出（官方仅群聊场景有效）。

QQ 侧约束（发送者需群管理员、每群每天 1 次）仓库不校验——被平台拒绝属
平台约束而非仓库回归；真实渲染与限额待联调确认。

用法（群聊或私聊触发）：
  at全体    → 群聊：发 CQ 文本路径 + Markdown 路径两条测试；
              私聊：发剥离测试一条（消息应不带 @全体 到达）。
"""

import json

from nonebot import on_command
from nonebot.adapters.onebot.v11 import Bot, Event, GroupMessageEvent
from nonebot.permission import SUPERUSER

at_all_test = on_command("at全体", permission=SUPERUSER, priority=5)


@at_all_test.handle()
async def handle_at_all(bot: Bot, event: Event):
    lines = []
    if isinstance(event, GroupMessageEvent):
        gid = str(event.group_id)
        # 1. CQ 文本路径：[CQ:at,qq=all] → <qqbot-at-everyone />
        try:
            await bot.call_api(
                "send_group_msg", group_id=gid,
                message="[CQ:at,qq=all] @全体 CQ 文本路径测试",
            )
            lines.append("✅ CQ 文本路径：回执成功")
        except Exception as e:
            lines.append(f"❌ CQ 文本路径失败：{e}")
        # 2. Markdown 路径：markdown 内容内嵌 [CQ:at,qq=all]
        md = json.dumps(
            {"content": "@全体 Markdown 路径测试 [CQ:at,qq=all]"}, ensure_ascii=False
        )
        try:
            await bot.call_api("send_group_msg", group_id=gid, message=f"[CQ:markdown,data={md}]")
            lines.append("✅ Markdown 路径：回执成功")
        except Exception as e:
            lines.append(f"❌ Markdown 路径失败：{e}")
        lines.append(
            "人工确认口径：群成员应看到官方 @全体成员 标签（<qqbot-at-everyone /> 渲染）；"
            "若消息出现 [CQ:at,qq=all] 字面量则解析失败。"
        )
        lines.append(
            "注意：QQ 侧约束（发送者需群管理员、每群每天 1 次）仓库不校验，"
            "被拒属平台约束非回归；真实渲染与限额待联调确认。"
        )
    else:
        # 私聊：C2C 剥离不产出
        try:
            await bot.call_api(
                "send_private_msg", user_id=str(event.user_id),
                message="[CQ:at,qq=all] 私聊剥离测试（本条应不带 @全体 到达）",
            )
            lines.append("✅ 私聊路径：回执成功")
        except Exception as e:
            lines.append(f"❌ 私聊路径失败：{e}")
        lines.append("人工确认口径：私聊消息不应出现 @全体（C2C 剥离不产出，官方仅群聊场景有效）。")
    await at_all_test.finish("\n".join(lines))
"""
get_group_announces 测试插件

触发指令：群公告（仅超级用户）
功能：调用 Gensokyo 扩展 API get_group_announces 拉取群公告列表
（QQ 官方 v2 GET /v2/groups/{group_openid}/announces，限流 30QPS；
入群须知 type=instruction 仅在首页返回且排在最前）。

参数：
- group_id 必填（当前群，自动获取）
- limit 可选（单页数量，默认 10，官方上限 50 —— 超出由服务端截断并记录警告日志）
- cursor 可选（分页游标，取自上一次响应的 next_cursor；空串或缺省为首页）

用法（群聊触发）：
  群公告              → 拉取第一页（默认 limit 10）
  群公告 20           → 单页 20 条（超 50 服务端截断）
  群公告 20 <cursor>  → 按游标翻页

错误码：11253 应用无接口访问权限（该接口仅白名单机器人可用）；
缺少 group_id 回 retcode:1400；群 OpenID 反查失败或上游调用失败回 retcode:100。
注：官方响应结构与 cursor 格式尚未完全核验，待联调确认；字段以 fork 的
GetGroupAnnounces 实现为准（announces[] 空列表统一转成 []）。
"""

from nonebot import on_command
from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent, Message
from nonebot.params import CommandArg
from nonebot.permission import SUPERUSER

group_announces_test = on_command("群公告", permission=SUPERUSER, priority=5)


def mask_id(value) -> str:
    """长 ID（OpenID）脱敏：保留前 4 后 4，中间掩码。"""
    s = str(value)
    if len(s) <= 8:
        return s
    return f"{s[:4]}***{s[-4:]}"


@group_announces_test.handle()
async def handle_group_announces_test(
    bot: Bot, event: GroupMessageEvent, args: Message = CommandArg()
) -> None:
    parts = args.extract_plain_text().strip().split()
    params = {"group_id": str(event.group_id)}
    if parts and parts[0].isdigit():
        params["limit"] = int(parts[0])
    if len(parts) > 1:
        params["cursor"] = parts[1]

    try:
        result = await bot.call_api("get_group_announces", **params)
    except Exception as e:
        if "11253" in str(e):
            await group_announces_test.finish(
                f"⚠️ 环境受限：应用无该接口访问权限（11253，该接口仅白名单机器人可用）：{e}"
            )
        await group_announces_test.finish(f"❌ 拉取群公告失败：{e}")

    announces = result.get("announces") or []
    next_cursor = result.get("next_cursor") or ""

    if not announces:
        lines = ["📭 本群暂无公告（上游返回 nil 时服务端统一转成 []，属契约行为）"]
    else:
        lines = [f"📢 群公告共 {len(announces)} 条："]
        for i, item in enumerate(announces, start=1):
            content = str(item.get("content", ""))
            if len(content) > 40:
                content = content[:40] + "…"
            kind = "入群须知" if item.get("type") == "instruction" else "公告"
            pinned = "📌置顶 " if item.get("pinned") else ""
            lines.append(
                f"· [{i}]{pinned}[{kind}] {content}"
                f" | 发布：{item.get('publisher_name', '?')}"
                f"（{mask_id(item.get('publisher_openid', ''))}）"
                f" | 时间：{item.get('publish_time', '?')}"
                f" | 阅读：{item.get('read_count', '?')}"
                f" | 图片：{len(item.get('images') or [])}"
            )
    if next_cursor:
        lines.append(f"（next_cursor={next_cursor}，可翻页：群公告 <limit> {next_cursor}）")
    else:
        lines.append("（next_cursor 空 = 无更多）")
    await group_announces_test.finish("\n".join(lines))
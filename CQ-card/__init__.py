from nonebot import on_keyword
from nonebot.adapters.onebot.v11 import Bot, Event, GroupMessageEvent, Message

# 监听群聊中的 "card" 关键词
card_matcher = on_keyword({"card"}, priority=10, block=True)

@card_matcher.handle()
async def handle_fixed_card(bot: Bot, event: Event):
    if not isinstance(event, GroupMessageEvent):
        await card_matcher.finish("❌ 仅支持群聊")

    # 固定卡片内容（官方 [CQ:card] 四字段 title/desc/pic/url，缺一不可）
    # 旧载荷问题：pic 为本机绝对路径（不存在时上传失败卡片被丢弃）、url 缺协议头；
    # 改用公网可达 URL。注意：title 缺失或超长（>50 字符）、desc 缺失或超长（>200 字符）
    # 会让整条消息回 1400——本插件的 title/desc 已满足长度约束。
    title = "卡片测试标题"
    desc = "卡片测试内容"
    pic = "https://picsum.photos/200"
    url = "https://www.bilibili.com"

    # 构造 CQ 码
    cq_code = f"[CQ:card,title={title},desc={desc},pic={pic},url={url}]"

    await card_matcher.send(Message(cq_code))
    await card_matcher.finish("✅ 卡片已发送")
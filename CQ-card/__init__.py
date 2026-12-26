"""
[CQ:card] 图文卡片测试插件（msg_type=8）

触发指令：card（关键词）
- 群聊触发：发纯卡片（[CQ:card] 官方四字段 title/desc/pic/url，缺一不可）。
- 私聊触发：跑 C2C 卡片套件（官方 2026-10-28 起 msg_type=8 支持单聊，
  tuwen 字段与群聊逐字段一致）：
  1) 内联转换：文本 + [CQ:card] → 整条消息转为 msg_type=8，正文置空；
  2) 纯卡片：无文本 → 独立发送一条 msg_type=8；
  3) wakeup 卡：send_private_msg_wakeup 卡片召回（原「丢弃+warn」，现支持；
     卡片因 pic/url 缺失被跳过时末尾仍发占位唤醒）；
  4) markdown+卡片：C2C Markdown(MsgType=2)+card → 卡片作独立 msg_type=8
     消息补发，共 2 次发送（群聊侧维持「markdown 优先、卡片丢弃」规则）。

字段约束（平台校验，非仓库预校验）：
- title 必填 1~50 字符、desc 必填 1~200 字符、pic_url/url https 且 ≤1024 字节——
  Go 侧不做本地预校验，缺失/超长时官方接口回 retcode 1400、整条消息不发送；
- pic 或 url 参数缺失 → Gensokyo 发送前丢弃卡片、正文以文本照常发出（本地保护，
  不会走到 1400）。
- 本插件的 title/desc 已满足长度约束；收到 1400 即平台校验结果。

依赖说明：C2C 卡片各路径需 Phase 2 构建（主仓 PR #77 未合并）；旧构建下
私聊卡片被丢弃或走 legacy 行为，失败/丢弃属预期、不属新回归。
"""

import json

from nonebot import on_keyword
from nonebot.adapters.onebot.v11 import Bot, Event, GroupMessageEvent, Message

# 监听群聊/私聊中的 "card" 关键词
card_matcher = on_keyword({"card"}, priority=10, block=True)

# 固定卡片内容（官方 [CQ:card] 四字段 title/desc/pic/url，缺一不可）
# 旧载荷问题：pic 为本机绝对路径（不存在时上传失败卡片被丢弃）、url 缺协议头；
# 改用公网可达 URL。注意：title 缺失或超长（>50 字符）、desc 缺失或超长（>200 字符）
# 会让整条消息回 1400——这是平台校验（Go 侧不预校验），本插件的 title/desc 已满足长度约束。
TITLE = "卡片测试标题"
DESC = "卡片测试内容"
PIC = "https://picsum.photos/200"
URL = "https://www.bilibili.com"


def _card_cq() -> str:
    return f"[CQ:card,title={TITLE},desc={DESC},pic={PIC},url={URL}]"


@card_matcher.handle()
async def handle_card(bot: Bot, event: Event):
    if isinstance(event, GroupMessageEvent):
        # 群聊：纯卡片单独成条（正文会被卡片路径清空，不与文本拼接）
        await card_matcher.send(Message(_card_cq()))
        await card_matcher.finish("✅ 卡片已发送（群聊纯卡片 msg_type=8）")

    # 私聊：C2C 卡片套件（4 路径，主仓 phase2_c2c_card_test.go 钉住）
    uid = str(event.user_id)
    lines = ["C2C 卡片套件（官方 2026-10-28 起 msg_type=8 支持单聊）："]

    # 1. 内联转换：文本 + [CQ:card] → 整条消息转为 msg_type=8（正文置空）
    try:
        await bot.call_api(
            "send_private_msg", user_id=uid, message=f"私聊卡片内联测试 {_card_cq()}"
        )
        lines.append("✅ 内联转换：回执成功（人工确认：整条消息应转为 msg_type=8、正文置空）")
    except Exception as e:
        lines.append(f"❌ 内联转换失败：{e}")

    # 2. 纯卡片：无文本 → 独立发送一条 msg_type=8
    try:
        await bot.call_api("send_private_msg", user_id=uid, message=_card_cq())
        lines.append("✅ 纯卡片：回执成功（人工确认：应收到独立 msg_type=8）")
    except Exception as e:
        lines.append(f"❌ 纯卡片失败：{e}")

    # 3. wakeup 卡：send_private_msg_wakeup 卡片召回（原「丢弃+warn」，现支持）
    try:
        await bot.call_api("send_private_msg_wakeup", user_id=uid, message=_card_cq())
        lines.append("✅ wakeup 卡：回执成功（人工确认：send_private_msg_wakeup 卡片召回已支持，纯卡场景）")
    except Exception as e:
        lines.append(f"❌ wakeup 卡失败：{e}")

    # 4. markdown+卡片：卡片作独立 msg_type=8 消息补发（共 2 次发送）
    md = json.dumps({"content": "私聊 Markdown+卡片测试"}, ensure_ascii=False)
    try:
        await bot.call_api(
            "send_private_msg", user_id=uid, message=f"[CQ:markdown,data={md}]{_card_cq()}"
        )
        lines.append("✅ markdown+卡片：回执成功（人工确认：应看到 2 条消息——Markdown 正文 + 独立卡片 msg_type=8）")
    except Exception as e:
        lines.append(f"❌ markdown+卡片失败：{e}")

    lines.append(
        "字段限制：title 1~50 / desc 1~200 / pic_url、url https≤1024 字节为平台校验"
        "（超长回 1400、整条不发送；Go 侧不预校验，区别于仓库预校验）；"
        "pic/url 缺失时 Gensokyo 丢弃卡片、正文以文本照常发出。"
    )
    lines.append("C2C 路径需 Phase 2 构建（主仓 PR #77 未合并），旧构建失败/丢弃属预期。")
    await card_matcher.finish("\n".join(lines))